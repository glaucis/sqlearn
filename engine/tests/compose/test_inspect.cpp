/// @file
/// Static or dynamic (spec §4.2 of docs/specs/native-engine-g3-steps.md, ADR
/// 0075, ADR 0028): a step's declaration is trusted; an undeclared step is
/// inspected, its `to_apply` called with references in place of its learned
/// values, and the answer remembered by its identity for the session.
#include "compose/compose.hpp"

#include "core/error.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cstddef>
#include <exception>
#include <limits>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <new>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::compose::Inspections;
using sq::compose::kind_of;
using sq::core::StepError;
using sq::step::Applied;
using sq::step::Field;
using sq::step::Kind;
using sq::step::Learned;
using sq::step::Learns;
using sq::step::Output;
using sq::step::Schema;

/// What a probe's `to_apply` gives.
enum class Gives : unsigned char {
    expression,      ///< One expression: the column minus its learned `low`.
    outputs,         ///< A mapping of fixed labels: `low` and `high`.
    throws,          ///< A failure, whatever it is given.
    needs_the_value, ///< A failure when `low` is not a known value.
    branches,        ///< The column itself for a constant `low`, minus it for a reference.
    interrupts,      ///< DuckDB's interrupt.
    stops,           ///< A stop the bindings raise for Python's KeyboardInterrupt.
    exhausts,        ///< Memory running out.
    ignores,         ///< The column itself, no learned value read.
    alternates,      ///< Minus `low` on odd calls, plus it on even ones.
    zero_guard,      ///< The column itself when `low` is a known 0, else minus it.
    raises_at_zero,  ///< A failure when `low` is a known 0, else minus it.
    stops_at_zero,   ///< The user's interrupt when `low` is a known 0, else minus it.
    raises_once,     ///< A failure on the first call alone, else minus `low`.
    largest_guard    ///< The column itself when `low` is the largest finite DOUBLE.
};

/// A step whose `to_apply` gives what it is told to, and counts its calls.
class Probe final : public sq::step::Step {
public:
    explicit Probe(Gives gives, std::optional<Kind> declared = std::nullopt,
                   std::optional<std::string> identity = std::nullopt)
        : gives_(gives), declared_(declared), identity_(std::move(identity)) {}

    [[nodiscard]] std::string name() const override { return "probe"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        std::vector<std::string> out;
        out.reserve(schema.size());
        for (const Field &field : schema) {
            out.push_back(field.name);
        }
        return out;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        if (nothing_) {
            return learns;
        }
        learns.push_back({.name = "low", .aggregate = sq::expr::call("min", [&] {
                                             std::vector<sq::expr::Tree> args;
                                             args.push_back(sq::expr::column(x.name));
                                             return args;
                                         }())});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        ++calls_;
        seen_ = x.name;
        if (gives_ == Gives::ignores) {
            return sq::expr::column(x.name);
        }
        const duckdb::Value *low = learned.value("low");
        const bool zero = low != nullptr && !low->IsNull() && low->type().IsNumeric() &&
                          low->GetValue<double>() == 0.0;
        given_.push_back(low == nullptr ? std::nullopt : std::optional(low->type()));
        if (resets_ != nullptr) {
            // The session is reset while the step's own code runs.
            resets_->clear();
        }
        switch (gives_) {
        case Gives::expression:
            break;
        case Gives::outputs: {
            std::vector<Output> outputs;
            outputs.push_back({.label = "low", .expression = sq::expr::column(x.name)});
            outputs.push_back({.label = "high", .expression = sq::expr::column(x.name)});
            return outputs;
        }
        case Gives::throws:
            throw std::runtime_error("this step cannot be applied");
        case Gives::interrupts:
            throw duckdb::InterruptException();
        case Gives::stops:
            throw sq::core::Stop(std::make_exception_ptr(std::runtime_error("interrupted")));
        case Gives::exhausts:
            throw std::bad_alloc();
        case Gives::branches:
            if (learned.value("low") != nullptr) {
                return sq::expr::column(x.name);
            }
            break;
        case Gives::needs_the_value:
            if (learned.value("low") == nullptr) {
                throw std::runtime_error("low is not known yet");
            }
            break;
        case Gives::ignores:
            break;
        case Gives::alternates:
        case Gives::zero_guard:
        case Gives::raises_at_zero:
        case Gives::stops_at_zero:
        case Gives::raises_once:
        case Gives::largest_guard:
            if (auto given = stronger(x, learned, zero)) {
                return std::move(*given);
            }
            break;
        }
        std::vector<sq::expr::Tree> args;
        args.push_back(sq::expr::column(x.name));
        args.push_back(learned["low"].Copy());
        return sq::expr::call("-", std::move(args));
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return declared_; }

    /// Answer as the probes of the stronger test do.
    /// @param x The column.
    /// @param learned Its learned values.
    /// @param zero Whether `low` is a known 0.
    /// @return Its own answer, or nothing for the column minus `low`.
    [[nodiscard]] std::optional<Applied> stronger(const Field &x, const Learned &learned,
                                                  bool zero) const {
        switch (gives_) {
        case Gives::alternates:
            if (calls_ % 2 == 0) {
                std::vector<sq::expr::Tree> args;
                args.push_back(sq::expr::column(x.name));
                args.push_back(learned["low"].Copy());
                return sq::expr::call("+", std::move(args));
            }
            return std::nullopt;
        case Gives::zero_guard:
            return zero ? std::optional<Applied>(sq::expr::column(x.name)) : std::nullopt;
        case Gives::raises_at_zero:
            if (zero) {
                throw std::runtime_error("no spread");
            }
            return std::nullopt;
        case Gives::stops_at_zero:
            if (zero) {
                throw sq::core::Stop(std::make_exception_ptr(std::runtime_error("interrupted")));
            }
            return std::nullopt;
        case Gives::raises_once:
            if (calls_ == 1) {
                throw std::runtime_error("only the first time");
            }
            return std::nullopt;
        case Gives::largest_guard: {
            const duckdb::Value *low = learned.value("low");
            const bool largest = low != nullptr && !low->IsNull() &&
                                 low->type() == duckdb::LogicalType::DOUBLE &&
                                 low->GetValue<double>() == std::numeric_limits<double>::max();
            return largest ? std::optional<Applied>(sq::expr::column(x.name)) : std::nullopt;
        }
        case Gives::expression:
        case Gives::outputs:
        case Gives::throws:
        case Gives::needs_the_value:
        case Gives::branches:
        case Gives::interrupts:
        case Gives::stops:
        case Gives::exhausts:
        case Gives::ignores:
            return std::nullopt;
        }
        return std::nullopt;
    }

    [[nodiscard]] std::optional<std::string> identity() const override { return identity_; }

    [[nodiscard]] bool built_in() const override { return !users_; }

    /// Make the step a user's, as a Python step is.
    void users() { users_ = true; }

    /// Make `to_learn` give nothing.
    void learns_nothing() { nothing_ = true; }

    /// Return the type of `low` each call was given: nothing for a
    /// reference.
    [[nodiscard]] const std::vector<std::optional<duckdb::LogicalType>> &given() const {
        return given_;
    }

    /// Return how many times `to_apply` was called.
    [[nodiscard]] std::size_t calls() const { return calls_; }

    /// Return the column `to_apply` was last given.
    [[nodiscard]] const std::string &seen() const { return seen_; }

    /// Have `to_apply` empty a memory, as a session reset in its midst does.
    void resets(Inspections &memory) { resets_ = &memory; }

private:
    Inspections *resets_ = nullptr;
    bool users_ = false;
    bool nothing_ = false;
    mutable std::vector<std::optional<duckdb::LogicalType>> given_;
    Gives gives_;
    std::optional<Kind> declared_;
    std::optional<std::string> identity_;
    mutable std::size_t calls_ = 0;
    mutable std::string seen_;
};

/// A step that passes every column through, learning nothing.
class Pass final : public sq::step::Step {
public:
    explicit Pass(bool both = false) : both_(both) {}

    [[nodiscard]] std::string name() const override { return both_ ? "both" : "pass"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        std::vector<std::string> out;
        out.reserve(schema.size());
        for (const Field &field : schema) {
            out.push_back(field.name);
        }
        return out;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        (void)x;
        return {};
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return false; }

    [[nodiscard]] bool declares_both_kinds() const override { return both_; }

private:
    bool both_;
};

/// A step learning `low` over every column whose `to_apply` needs its value
/// on `city` alone: inspected on `age`, the first column, it is static.
class Choosy final : public sq::step::Step {
public:
    [[nodiscard]] std::string name() const override { return "choosy"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        std::vector<std::string> out;
        out.reserve(schema.size());
        for (const Field &field : schema) {
            out.push_back(field.name);
        }
        return out;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        std::vector<sq::expr::Tree> args;
        args.push_back(sq::expr::column(x.name));
        Learns learns;
        learns.push_back({.name = "low", .aggregate = sq::expr::call("min", std::move(args))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        if (x.name == "city" && learned.value("low") == nullptr) {
            throw std::runtime_error("low is not known yet");
        }
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<std::string> identity() const override { return "choosy"; }
};

/// A database of a test's own, for the inspections' binding.
class Connected {
public:
    /// Return its connection's context.
    [[nodiscard]] duckdb::ClientContext &context() const { return *con_.context; }

private:
    duckdb::DuckDB db_{nullptr};
    mutable duckdb::Connection con_{db_};
};

/// The columns reaching a step: `age` and `city`.
Schema reaching() {
    return {{.name = "age", .type = duckdb::LogicalType::DOUBLE},
            {.name = "city", .type = duckdb::LogicalType::VARCHAR}};
}

} // namespace

TEST_CASE("a declared step is trusted, not inspected", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe stable(Gives::throws, Kind::stable, "probe()");
    CHECK(kind_of(stable, reaching(), memory, connected.context()) == Kind::stable);
    CHECK(stable.calls() == 0);
    const Probe dynamic(Gives::expression, Kind::dynamic, "probe()");
    CHECK(kind_of(dynamic, reaching(), memory, connected.context()) == Kind::dynamic);
    CHECK(dynamic.calls() == 0);
}

TEST_CASE("one expression back is a static step", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::expression);
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::stable);
    // It reads low, a doubt: asked with references twice, then with
    // constants of the type min(age) binds to, then with each extreme a
    // DOUBLE takes (NULL, 0, NaN, infinity, minus infinity, its largest).
    CHECK(probe.calls() == 9);
    // The first column the step reads.
    CHECK(probe.seen() == "age");
}

TEST_CASE("a step reading no column is inspected on a column named x", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::expression);
    CHECK(kind_of(probe, {}, memory, connected.context()) == Kind::stable);
    CHECK(probe.seen() == "x");
}

TEST_CASE("a mapping or pairs back is a dynamic step, even with fixed names",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::outputs);
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::dynamic);
}

TEST_CASE("a to_apply that throws on a placeholder is a dynamic step", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe needs(Gives::needs_the_value);
    CHECK(kind_of(needs, reaching(), memory, connected.context()) == Kind::dynamic);
    const Probe throws(Gives::throws);
    CHECK(kind_of(throws, reaching(), memory, connected.context()) == Kind::dynamic);
}

TEST_CASE("an inspection is remembered by identity", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::needs_the_value, std::nullopt, "probe(cols='age')");
    for (int time = 0; time < 3; ++time) {
        CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::dynamic);
    }
    // A failure is a doubt: asked again, it fails again, the same answer.
    CHECK(probe.calls() == 2);
    // Another step of the same identity takes the remembered answer.
    const Probe same(Gives::expression, std::nullopt, "probe(cols='age')");
    CHECK(kind_of(same, reaching(), memory, connected.context()) == Kind::dynamic);
    CHECK(same.calls() == 0);
    // Emptied, the memory inspects again.
    memory.clear();
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::dynamic);
    CHECK(probe.calls() == 4);
}

TEST_CASE("an inspection started before a reset stores nothing in the new session",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    Probe probe(Gives::needs_the_value, std::nullopt, "probe(cols='age')");
    probe.resets(memory);
    // The answer is right for the step, and kept from the session it came
    // from alone: the memory the reset emptied stays empty.
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::dynamic);
    CHECK(memory.size() == 0);
    CHECK_FALSE(memory.recall("probe(cols='age')").has_value());
    // The next inspection, in the new session, is remembered.
    const Probe again(Gives::needs_the_value, std::nullopt, "probe(cols='age')");
    CHECK(kind_of(again, reaching(), memory, connected.context()) == Kind::dynamic);
    CHECK(memory.size() == 1);
}

TEST_CASE("a step with no identity is inspected each time", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::expression);
    for (int time = 0; time < 3; ++time) {
        CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::stable);
    }
    CHECK(probe.calls() == 27);
}

TEST_CASE("declaring both kinds is refused", "[compose][inspect]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const auto input = sq::compose::input(con, "SELECT 1.0 AS age");
    const Pass first;
    const Pass both(true);
    const std::array<const sq::step::Step *, 2> steps{&first, &both};
    try {
        sq::compose::Inspections memory;
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("learn did not refuse a step declaring both kinds");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "both (step 2) declares both static=True and dynamic=True, which contradict each "
              "other. Why: static says its outputs never depend on what it learns, dynamic that "
              "they do. Fix: declare one, or neither (sqlearn will then detect it).");
        CHECK(error.step() == "both");
        CHECK(error.position() == 2);
    }
}

TEST_CASE("an interrupt during an inspection stops it and is not remembered",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe interrupted(Gives::interrupts, std::nullopt, "interrupted()");
    CHECK_THROWS_AS(kind_of(interrupted, reaching(), memory, connected.context()),
                    duckdb::InterruptException);
    const Probe stopped(Gives::stops, std::nullopt, "stopped()");
    try {
        (void)kind_of(stopped, reaching(), memory, connected.context());
        FAIL("kind_of did not let the stop through");
    } catch (const sq::core::Stop &stop) {
        // What the bindings stopped with is kept, to be raised again.
        CHECK_THROWS_AS(std::rethrow_exception(stop.inner()), std::runtime_error);
    }
    const Probe exhausted(Gives::exhausts, std::nullopt, "exhausted()");
    CHECK_THROWS_AS(kind_of(exhausted, reaching(), memory, connected.context()), std::bad_alloc);
    CHECK(memory.size() == 0);
    // Asked again, each is inspected again, never answered from memory.
    CHECK_THROWS_AS(kind_of(stopped, reaching(), memory, connected.context()), sq::core::Stop);
    CHECK(stopped.calls() == 2);
}

TEST_CASE("a step learning finds dynamic is applied as it learned, its inspection kept",
          "[compose][inspect]") {
    const Connected connected;
    // Nothing in its run reads it, so learning asks its to_apply on the real
    // columns, with references, and records what it found for apply; the
    // inspection's memory, keyed by class and settings, keeps its answer.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const auto input = sq::compose::input(con, "SELECT 1.0 AS age, 'a' AS city");
    Inspections memory;
    const Choosy choosy;
    REQUIRE(kind_of(choosy, reaching(), memory, connected.context()) == Kind::stable);
    const Pass pass;
    const std::array<const sq::step::Step *, 2> steps{&pass, &choosy};
    const auto learning = sq::compose::learn_chain(con, input, steps, memory);
    REQUIRE(learning.kinds.size() == 2);
    CHECK_FALSE(learning.kinds.at(0).has_value());
    CHECK(learning.kinds.at(1) == Kind::dynamic);
    // A step whose to_apply builds from references learned as static.
    const auto ages = sq::compose::input(con, "SELECT 1.0 AS age");
    const Probe plain(Gives::expression);
    const std::array<const sq::step::Step *, 1> alone{&plain};
    CHECK(sq::compose::learn_chain(con, ages, alone, memory).kinds.at(0) == Kind::stable);
    CHECK(kind_of(choosy, reaching(), memory, connected.context()) == Kind::stable);
}

TEST_CASE("an inspection asks with references, then constants of the learned types",
          "[compose][inspect]") {
    const Connected connected;
    // min(age) over a DOUBLE binds to DOUBLE: the second set is a DOUBLE.
    Inspections memory;
    const Probe probe(Gives::expression);
    REQUIRE(kind_of(probe, reaching(), memory, connected.context()) == Kind::stable);
    REQUIRE(probe.given().size() == 9);
    CHECK_FALSE(probe.given().at(0).has_value());
    CHECK_FALSE(probe.given().at(1).has_value());
    CHECK(probe.given().at(2) == duckdb::LogicalType::DOUBLE);
}

TEST_CASE("a step whose answer changes with a constant is dynamic", "[compose][inspect]") {
    const Connected connected;
    // One expression each time, but not the same one (#126 G7).
    Inspections memory;
    const Probe probe(Gives::branches, std::nullopt, "branches()");
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::dynamic);
    // References twice (it reads low, a doubt), then the constants.
    CHECK(probe.calls() == 3);
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::dynamic);
    CHECK(probe.calls() == 3);
}

TEST_CASE("a user's step declared static whose answers differ is refused naming the value",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    Probe lying(Gives::branches, Kind::stable, "lying()");
    lying.users();
    try {
        (void)kind_of(lying, reaching(), memory, connected.context());
        FAIL("kind_of trusted a declaration the two sets contradict");
    } catch (const sq::step::NeedsLearned &needs) {
        CHECK(needs.name() == "low");
        CHECK_FALSE(needs.loops());
    }
    CHECK(memory.size() == 0);
}

TEST_CASE("a user's honest static declaration is checked once per identity", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    Probe honest(Gives::expression, Kind::stable, "honest()");
    honest.users();
    for (int time = 0; time < 3; ++time) {
        CHECK(kind_of(honest, reaching(), memory, connected.context()) == Kind::stable);
    }
    // In doubt as an undeclared step is: the repeat and the six extremes.
    CHECK(honest.calls() == 9);
    // A built-in step's declaration is trusted, never checked.
    const Probe built_in(Gives::branches, Kind::stable, "built_in()");
    CHECK(kind_of(built_in, reaching(), memory, connected.context()) == Kind::stable);
    CHECK(built_in.calls() == 0);
}

TEST_CASE("a user's static declaration that fails on a stand-in is left to learning",
          "[compose][inspect]") {
    const Connected connected;
    // ASSUMPTION: a failure is no proven lie; the planner and learning raise
    // it with the step's position, as before the check.
    Inspections memory;
    Probe failing(Gives::throws, Kind::stable, "failing()");
    failing.users();
    CHECK(kind_of(failing, reaching(), memory, connected.context()) == Kind::stable);
    CHECK(memory.size() == 0);
}

TEST_CASE("a user's static declaration learning nothing is remembered as checked",
          "[compose][inspect]") {
    // Nothing learned, nothing can lie: not checked again at each planning.
    const Connected connected;
    Inspections memory;
    Probe empty(Gives::expression, Kind::stable, "empty()");
    empty.users();
    empty.learns_nothing();
    CHECK(kind_of(empty, reaching(), memory, connected.context()) == Kind::stable);
    CHECK(memory.size() == 1);
}

// The levels (#126, Tomas's item of 2026-12-18): on doubt (a failure, a
// learned value read, different shapes), the stronger test asks the same
// references twice, then each extreme constant the learned types take.

TEST_CASE("a step reading no learned value is in no doubt: asked once a set",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::ignores, std::nullopt, "ignores()");
    for (int time = 0; time < 3; ++time) {
        CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::stable);
    }
    CHECK(probe.calls() == 2);
}

TEST_CASE("a step answering the same references differently is refused, never remembered",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::alternates, std::nullopt, "alternates()");
    CHECK_THROWS_AS(kind_of(probe, reaching(), memory, connected.context()),
                    sq::step::Nondeterministic);
    CHECK(probe.calls() == 2);
    CHECK(memory.size() == 0);
    // Failing once and not again is no deterministic answer either.
    const Probe once(Gives::raises_once, std::nullopt, "once()");
    CHECK_THROWS_AS(kind_of(once, reaching(), memory, connected.context()),
                    sq::step::Nondeterministic);
    CHECK(once.calls() == 2);
    // A user's step declared static is held to the same.
    Probe declared(Gives::alternates, Kind::stable, "declared()");
    declared.users();
    CHECK_THROWS_AS(kind_of(declared, reaching(), memory, connected.context()),
                    sq::step::Nondeterministic);
    CHECK(memory.size() == 0);
}

TEST_CASE("a step answering differently is refused naming it and its position",
          "[compose][inspect]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const auto input = sq::compose::input(con, "SELECT 1.0 AS age");
    const Pass first;
    const Probe probe(Gives::alternates);
    const std::array<const sq::step::Step *, 2> steps{&first, &probe};
    try {
        Inspections memory;
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("learn did not refuse a step answering the same references differently");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "probe (step 2) gave two different answers from its to_apply() to the same "
              "learned values. Why: sqlearn calls to_apply more than once while it learns "
              "(to inspect the step and to learn it), then keeps the answer it gives with "
              "the real values for apply, so its answer may depend only on the column, the "
              "learned values and the step's settings. Fix: build to_apply's answer "
              "from x, learned and the settings alone, keeping counters, random draws and "
              "the clock out of it; randomness the data needs belongs in the SQL it "
              "returns (DuckDB's random()).");
        CHECK(error.step() == "probe");
        CHECK(error.position() == 2);
    }
}

TEST_CASE("a step branching on an extreme constant is dynamic", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::zero_guard, std::nullopt, "zero_guard()");
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::dynamic);
    // References twice, the constants, then NULL and 0, where it differs.
    CHECK(probe.calls() == 5);
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::dynamic);
    CHECK(probe.calls() == 5);
}

TEST_CASE("a raise on an extreme constant keeps a step dynamic, not refused",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::raises_at_zero, std::nullopt, "raises_at_zero()");
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::dynamic);
    CHECK(memory.size() == 1);
}

TEST_CASE("the user's interrupt in the stronger test passes through, not remembered",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::stops_at_zero, std::nullopt, "stops_at_zero()");
    CHECK_THROWS_AS(kind_of(probe, reaching(), memory, connected.context()), sq::core::Stop);
    CHECK(memory.size() == 0);
}

TEST_CASE("a user's step declared static branching on an extreme is refused naming the value",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    Probe lying(Gives::zero_guard, Kind::stable, "zero_lying()");
    lying.users();
    try {
        (void)kind_of(lying, reaching(), memory, connected.context());
        FAIL("kind_of trusted a declaration an extreme constant contradicts");
    } catch (const sq::step::NeedsLearned &needs) {
        CHECK(needs.name() == "low");
        CHECK_FALSE(needs.loops());
    }
    CHECK(memory.size() == 0);
    // A raise on an extreme is no proven lie: left to learning, unremembered.
    Probe raising(Gives::raises_at_zero, Kind::stable, "zero_raising()");
    raising.users();
    CHECK(kind_of(raising, reaching(), memory, connected.context()) == Kind::stable);
    CHECK(memory.size() == 0);
}

TEST_CASE("the largest extreme of a DOUBLE is its largest finite value", "[compose][inspect]") {
    // Infinity has its own set; the largest is the finite one, so a branch
    // on it (`if low == DBL_MAX`) is seen.
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::largest_guard, std::nullopt, "largest_guard()");
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::dynamic);
    // References twice, the constants, NULL, 0, NaN, both infinities, then
    // the largest, where it differs.
    CHECK(probe.calls() == 9);
}
