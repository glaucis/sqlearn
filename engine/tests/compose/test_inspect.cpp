/// @file
/// Static or dynamic (spec §4.2 of docs/specs/archived/native-engine-g3-steps.md, ADR
/// 0075, ADR 0028): a step's declaration is trusted; an undeclared step is
/// inspected, its `to_apply` called with references in place of its learned
/// values, and the answer remembered by its identity for the session.
#include "compose/compose.hpp"
#include "compose/stages.hpp"

#include "core/error.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cstddef>
#include <exception>
#include <functional>
// std::initializer_list, learns_of's parameter: misc-include-cleaner counts it
// used, include-what-you-use does not.
#include <initializer_list> // IWYU pragma: keep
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
#include <variant>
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
    raises_second,   ///< A failure on the second call alone, else minus `low`.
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
        if (last_ && !out.empty()) {
            return {out.back()};
        }
        return out;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        if (unlearnable_) {
            throw std::runtime_error("this step cannot learn");
        }
        if (nothing_) {
            return learns;
        }
        const std::string read = unbound_ ? "nowhere" : x.name;
        learns.push_back({.name = "low", .aggregate = sq::expr::call("min", [&] {
                                             std::vector<sq::expr::Tree> args;
                                             args.push_back(sq::expr::column(read));
                                             return args;
                                         }())});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        ++calls_;
        seen_ = x.name;
        seen_type_ = x.type;
        if (gives_ == Gives::ignores) {
            return sq::expr::column(x.name);
        }
        const duckdb::Value *low = learned.value("low");
        const bool zero = low != nullptr && !low->IsNull() && low->type().IsNumeric() &&
                          low->GetValue<double>() == 0.0;
        given_.push_back(low == nullptr ? std::nullopt : std::optional(low->type()));
        values_.push_back(low == nullptr ? std::nullopt : std::optional(*low));
        as_values_.push_back(learned.as_values());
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
        case Gives::raises_second:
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
        case Gives::raises_second:
            if (calls_ == failing_call()) {
                throw std::runtime_error("only this once");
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

    /// Return the one call that fails: the first or the second.
    [[nodiscard]] std::size_t failing_call() const { return gives_ == Gives::raises_once ? 1 : 2; }

    [[nodiscard]] std::optional<std::string> identity() const override { return identity_; }

    [[nodiscard]] bool built_in() const override { return !users_; }

    /// Make the step a user's, as a Python step is.
    void users() { users_ = true; }

    /// Make `to_learn` give nothing.
    void learns_nothing() { nothing_ = true; }

    /// Make `to_learn` fail.
    void unlearnable() { unlearnable_ = true; }

    /// Make the step read the last column alone.
    void reads_last() { last_ = true; }

    /// Make `to_learn`'s aggregate read a column no data has, which DuckDB
    /// does not bind.
    void unbound() { unbound_ = true; }

    /// Return the value of `low` each call was given: nothing for a
    /// reference.
    [[nodiscard]] const std::vector<std::optional<duckdb::Value>> &values() const {
        return values_;
    }

    /// Return whether each call was given its values as values.
    [[nodiscard]] const std::vector<bool> &as_values() const { return as_values_; }

    /// Return the type of `low` each call was given: nothing for a
    /// reference.
    [[nodiscard]] const std::vector<std::optional<duckdb::LogicalType>> &given() const {
        return given_;
    }

    /// Return how many times `to_apply` was called.
    [[nodiscard]] std::size_t calls() const { return calls_; }

    /// Return the column `to_apply` was last given.
    [[nodiscard]] const std::string &seen() const { return seen_; }

    /// Return the type of the column `to_apply` was last given.
    [[nodiscard]] const duckdb::LogicalType &seen_type() const { return seen_type_; }

    /// Have `to_apply` empty a memory, as a session reset in its midst does.
    void resets(Inspections &memory) { resets_ = &memory; }

private:
    Inspections *resets_ = nullptr;
    bool users_ = false;
    bool nothing_ = false;
    bool unlearnable_ = false;
    bool last_ = false;
    bool unbound_ = false;
    mutable std::vector<std::optional<duckdb::LogicalType>> given_;
    mutable std::vector<std::optional<duckdb::Value>> values_;
    mutable std::vector<bool> as_values_;
    Gives gives_;
    std::optional<Kind> declared_;
    std::optional<std::string> identity_;
    mutable std::size_t calls_ = 0;
    mutable std::string seen_;
    mutable duckdb::LogicalType seen_type_;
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

// The seams of the inspection (stages.hpp, detail::) and the levels' every
// branch, each pinned by Mull (#126, Task 11 of the contract plan).
// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each value is a
// stand-in's or an extreme's, as the contract gives it.

TEST_CASE("a typed stand-in is a small integer, else a date, time, interval or UUID text",
          "[compose][inspect]") {
    const std::array<duckdb::LogicalType, 9> types{
        duckdb::LogicalType::BIGINT, duckdb::LogicalType::DOUBLE,
        duckdb::LogicalType::DATE,   duckdb::LogicalType::TIMESTAMP,
        duckdb::LogicalType::TIME,   duckdb::LogicalType::INTERVAL,
        duckdb::LogicalType::UUID,   duckdb::LogicalType::LIST(duckdb::LogicalType::INTEGER),
        duckdb::LogicalType::VARCHAR};
    std::vector<std::string> texts;
    for (const auto &value : sq::compose::detail::typed_stand_ins(types)) {
        texts.push_back(value ? value->type().ToString() + " " + value->ToString() : "nothing");
    }
    // Slot k's integer is k + 1; its day is k + 1 too. ASSUMPTION: the
    // first text that casts wins, so a TIMESTAMP takes the date (midnight)
    // and an INTERVAL the time.
    CHECK(texts == std::vector<std::string>{
                       "BIGINT 1", "DOUBLE 2.0", "DATE 2001-02-03", "TIMESTAMP 2001-02-04 00:00:00",
                       "TIME 03:04:05", "INTERVAL 03:04:06",
                       "UUID 00000000-0000-4000-8000-000000000007", "INTEGER[] []", "VARCHAR 9"});
}

namespace {

using sq::compose::detail::StandIns;

/// Return a reference to slot `slot` of a stage, as `"<stage>"."<slot>"`.
sq::expr::Tree slot_ref(std::string_view stage, std::string_view slot) {
    return duckdb::make_uniq<duckdb::ColumnRefExpression>(duckdb::Identifier(std::string(slot)),
                                                          duckdb::Identifier(std::string(stage)));
}

/// Return `age - <low>`, the probes' answer.
sq::expr::Tree minus(sq::expr::Tree low) {
    std::vector<sq::expr::Tree> args;
    args.push_back(sq::expr::column("age"));
    args.push_back(std::move(low));
    return sq::expr::call("-", std::move(args));
}

/// Return whether two single expressions are one output, each with its set.
bool same(sq::expr::Tree one, const StandIns &one_set, sq::expr::Tree two,
          const StandIns &two_set) {
    return sq::compose::detail::same_output(Applied(std::move(one)), one_set,
                                            Applied(std::move(two)), two_set);
}

} // namespace

TEST_CASE("a reference to a slot is read as the other set's constant there", "[compose][inspect]") {
    const StandIns references(1);
    const StandIns two{duckdb::Value::DOUBLE(2.0)};
    const StandIns three{duckdb::Value::DOUBLE(3.0)};
    const auto two_tree = [] { return minus(sq::expr::constant(duckdb::Value::DOUBLE(2.0))); };
    CHECK(same(minus(slot_ref("learn", "v0")), references, two_tree(), two));
    // Either way round.
    CHECK(same(two_tree(), two, minus(slot_ref("learn", "v0")), references));
    // Another constant is another answer.
    CHECK_FALSE(same(minus(slot_ref("learn", "v0")), references, two_tree(), three));
    // Two constants of the step's own are compared as they are.
    CHECK(same(two_tree(), references, two_tree(), two));
    // Two references to one slot are the same; to two slots, not.
    const StandIns both(2);
    CHECK(same(minus(slot_ref("learn", "v1")), both, minus(slot_ref("learn", "v1")), both));
    CHECK_FALSE(same(minus(slot_ref("learn", "v0")), both, minus(slot_ref("learn", "v1")), both));
}

TEST_CASE("only the inspection's own slots are read as constants", "[compose][inspect]") {
    const StandIns references(1);
    const StandIns two{duckdb::Value::DOUBLE(2.0)};
    const auto two_tree = [] { return minus(sq::expr::constant(duckdb::Value::DOUBLE(2.0))); };
    // Another stage, a slot past the set, and a name of three parts are the
    // step's own references, left as they are.
    CHECK_FALSE(same(minus(slot_ref("other", "v0")), references, two_tree(), two));
    CHECK_FALSE(same(minus(slot_ref("learn", "v1")), references, two_tree(), two));
    CHECK_FALSE(same(minus(slot_ref("learn", "w0")), references, two_tree(), two));
    std::vector<duckdb::Identifier> three{duckdb::Identifier("s"), duckdb::Identifier("learn"),
                                          duckdb::Identifier("v0")};
    const bool three_parts =
        same(minus(duckdb::make_uniq<duckdb::ColumnRefExpression>(std::move(three))), references,
             two_tree(), two);
    CHECK_FALSE(three_parts);
    // A reference the step wrote itself while given a constant there is
    // its own, not a stand-in.
    CHECK_FALSE(same(minus(slot_ref("learn", "v0")), two, two_tree(), two));
    // A slot past the other set: no constant to read it as.
    const StandIns longer(2);
    CHECK_FALSE(same(minus(slot_ref("learn", "v1")), longer, two_tree(), two));
}

TEST_CASE("a reference read as a constant keeps its alias", "[compose][inspect]") {
    const StandIns references(1);
    const StandIns two{duckdb::Value::DOUBLE(2.0)};
    auto reference = slot_ref("learn", "v0");
    reference->SetAlias(duckdb::Identifier("low"));
    auto constant = sq::expr::constant(duckdb::Value::DOUBLE(2.0));
    constant->SetAlias(duckdb::Identifier("low"));
    const bool kept =
        same(minus(std::move(reference)), references, minus(std::move(constant)), two);
    CHECK(kept);
    auto unnamed = slot_ref("learn", "v0");
    unnamed->SetAlias(duckdb::Identifier("low"));
    const bool lost = same(minus(std::move(unnamed)), references,
                           minus(sq::expr::constant(duckdb::Value::DOUBLE(2.0))), two);
    CHECK_FALSE(lost);
}

TEST_CASE("two trees are the same only node by node", "[compose][inspect]") {
    const StandIns none;
    const auto parsed = [](std::string_view sql) { return sq::expr::parse(sql); };
    CHECK(same(parsed("a + f(b, 1)"), none, parsed("a + f(b, 1)"), none));
    // A node's class, its type, its alias, its children's count, its own
    // parts (a function's name, a literal).
    CHECK_FALSE(same(parsed("a + 1"), none, parsed("a"), none));
    CHECK_FALSE(same(parsed("a = b"), none, parsed("a <> b"), none));
    CHECK_FALSE(same(parsed("f(a)"), none, parsed("f(a, a)"), none));
    CHECK_FALSE(same(parsed("f(a)"), none, parsed("g(a)"), none));
    CHECK_FALSE(same(parsed("a + 1"), none, parsed("a + 2"), none));
    CHECK_FALSE(same(parsed("a + (b + 1)"), none, parsed("a + (b + 2)"), none));
    auto named = parsed("a + 1");
    named->SetAlias(duckdb::Identifier("n"));
    const bool top = same(std::move(named), none, parsed("a + 1"), none);
    CHECK_FALSE(top);
    // An alias on any child, the first as the last.
    std::vector<sq::expr::Tree> first;
    first.push_back(sq::expr::column("a"));
    first.front()->SetAlias(duckdb::Identifier("n"));
    first.push_back(sq::expr::column("b"));
    const bool child = same(sq::expr::call("f", std::move(first)), none, parsed("f(a, b)"), none);
    CHECK_FALSE(child);
}

TEST_CASE("outputs are the same only label by label, category by category", "[compose][inspect]") {
    const StandIns none;
    const auto outputs = [](std::vector<std::pair<std::string, bool>> labels) {
        std::vector<Output> out;
        out.reserve(labels.size());
        for (auto &[label, category] : labels) {
            out.push_back(
                {.label = label, .expression = sq::expr::column("age"), .category = category});
        }
        return Applied(std::move(out));
    };
    using sq::compose::detail::same_output;
    CHECK(same_output(outputs({{"a", false}, {"b", true}}), none,
                      outputs({{"a", false}, {"b", true}}), none));
    CHECK_FALSE(same_output(outputs({{"a", false}, {"b", true}}), none,
                            outputs({{"a", false}, {"c", true}}), none));
    CHECK_FALSE(same_output(outputs({{"a", false}, {"b", true}}), none,
                            outputs({{"a", false}, {"b", false}}), none));
    CHECK_FALSE(
        same_output(outputs({{"a", false}}), none, outputs({{"a", false}, {"b", true}}), none));
    CHECK_FALSE(same_output(outputs({{"a", false}}), none, Applied(sq::expr::column("age")), none));
    std::vector<Output> other;
    other.push_back({.label = "a", .expression = sq::expr::column("city")});
    const bool expression =
        same_output(outputs({{"a", false}}), none, Applied(std::move(other)), none);
    CHECK_FALSE(expression);
}

namespace {

/// How `Pair`'s `to_apply` answers.
enum class Pairs : unsigned char {
    plain,       ///< age - a - b, whatever it is given.
    on_b,        ///< age alone when b is a constant.
    on_both,     ///< age alone when a and b are both constants.
    throws,      ///< A failure, whatever it is given.
    on_constant, ///< A failure when a is a constant.
    on_either,   ///< age alone when a or b is a constant.
    a_fails      ///< A failure for a's constant alone, age alone for b's or both.
};

/// A step learning `a` (min) and `b` (max) of its column.
class Pair final : public sq::step::Step {
public:
    explicit Pair(Pairs gives, std::optional<Kind> declared = std::nullopt)
        : gives_(gives), declared_(declared) {}

    [[nodiscard]] std::string name() const override { return "pair"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        return {schema.front().name};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        for (const auto *function : {"min", "max"}) {
            std::vector<sq::expr::Tree> args;
            args.push_back(sq::expr::column(x.name));
            learns.push_back({.name = std::string(function) == "min" ? "a" : "b",
                              .aggregate = sq::expr::call(function, std::move(args))});
        }
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        ++calls_;
        const duckdb::Value *b_value = learned.value("b");
        given_b_.push_back(b_value == nullptr
                               ? "reference"
                               : b_value->type().ToString() + " " + b_value->ToString());
        if (auto own = answer(x, learned.value("a") != nullptr, b_value != nullptr)) {
            return std::move(*own);
        }
        std::vector<sq::expr::Tree> inner;
        inner.push_back(sq::expr::column(x.name));
        inner.push_back(learned["a"].Copy());
        std::vector<sq::expr::Tree> outer;
        outer.push_back(sq::expr::call("-", std::move(inner)));
        outer.push_back(learned["b"].Copy());
        return sq::expr::call("-", std::move(outer));
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return declared_; }

    [[nodiscard]] bool built_in() const override { return false; }

    /// Return its own answer, before the column minus both values.
    /// @param x The column.
    /// @param a Whether `a` is a constant.
    /// @param b Whether `b` is a constant.
    /// @return The column alone, or nothing for the column minus both.
    [[nodiscard]] std::optional<Applied> answer(const Field &x, bool a, bool b) const {
        if (gives_ == Pairs::throws) {
            throw std::runtime_error("no");
        }
        if (gives_ == Pairs::on_constant && a) {
            throw std::runtime_error("a is known");
        }
        if (gives_ == Pairs::a_fails && a && !b) {
            throw std::runtime_error("a alone");
        }
        return alone(a, b) ? std::optional<Applied>(sq::expr::column(x.name)) : std::nullopt;
    }

    /// Return whether it answers the column alone.
    /// @param a Whether `a` is a constant.
    /// @param b Whether `b` is a constant.
    /// @return Whether it does.
    [[nodiscard]] bool alone(bool a, bool b) const {
        switch (gives_) {
        case Pairs::on_b:
        case Pairs::a_fails:
            return b;
        case Pairs::on_both:
            return a && b;
        case Pairs::on_either:
            return a || b;
        case Pairs::plain:
        case Pairs::throws:
        case Pairs::on_constant:
            return false;
        }
        return false;
    }

    [[nodiscard]] std::size_t calls() const { return calls_; }

    /// Return what each call was given for `b`.
    [[nodiscard]] const std::vector<std::string> &given_b() const { return given_b_; }

private:
    Pairs gives_;
    std::optional<Kind> declared_;
    mutable std::size_t calls_ = 0;
    mutable std::vector<std::string> given_b_;
};

/// The slots of `Pair`'s two values.
std::array<std::pair<std::string, std::string>, 2> pair_slots() {
    return {{{"a", "v0"}, {"b", "v1"}}};
}

/// Return what a failure kept says.
std::string what_of(const std::exception_ptr &failure) {
    try {
        std::rethrow_exception(failure);
    } catch (const std::exception &error) {
        return error.what();
    }
}

/// Constants for `Pair`'s two slots.
StandIns pair_constants() {
    return {duckdb::Value::DOUBLE(1.0), duckdb::Value::DOUBLE(2.0)};
}

/// The column `Pair` is asked on.
Field age() {
    return {.name = "age", .type = duckdb::LogicalType::DOUBLE};
}

} // namespace

TEST_CASE("comparing the sets: one output is the same, its answer the constants'",
          "[compose][inspect]") {
    using sq::compose::detail::Compared;
    const Pair pair(Pairs::plain);
    const auto compared =
        sq::compose::detail::compare_sets(pair, age(), pair_slots(), pair_constants(), true, true);
    CHECK(compared.is == Compared::same);
    CHECK(compared.changed.empty());
    // The ruled order: references, then constants; no name asked when the
    // same.
    CHECK(pair.calls() == 2);
    const auto *tree = compared.answer ? std::get_if<sq::expr::Tree>(&*compared.answer) : nullptr;
    REQUIRE(tree != nullptr);
    CHECK((*tree)->ToString() == R"("-"("-"(age, CAST(1.0 AS DOUBLE)), CAST(2.0 AS DOUBLE)))");
}

TEST_CASE("comparing the sets names the value whose constant alone changes the answer",
          "[compose][inspect]") {
    using sq::compose::detail::Compared;
    const Pair on_b(Pairs::on_b);
    const auto named =
        sq::compose::detail::compare_sets(on_b, age(), pair_slots(), pair_constants(), false, true);
    CHECK(named.is == Compared::different);
    CHECK(named.changed == "b");
    // References, constants, then a's constant alone, then b's.
    CHECK(on_b.calls() == 4);
    // Not asked for the name: none, and no more calls.
    const Pair unnamed(Pairs::on_b);
    const auto plain = sq::compose::detail::compare_sets(unnamed, age(), pair_slots(),
                                                         pair_constants(), false, false);
    CHECK(plain.is == Compared::different);
    CHECK(plain.changed.empty());
    CHECK(unnamed.calls() == 2);
    // No constant alone changes it: the first value is named.
    const Pair on_both(Pairs::on_both);
    CHECK(sq::compose::detail::compare_sets(on_both, age(), pair_slots(), pair_constants(), false,
                                            true)
              .changed == "a");
    // Each value's constant alone changes it: the first is named.
    const Pair on_either(Pairs::on_either);
    CHECK(sq::compose::detail::compare_sets(on_either, age(), pair_slots(), pair_constants(), false,
                                            true)
              .changed == "a");
    // A failure on a value's constant alone names it, before a later one.
    const Pair a_fails(Pairs::a_fails);
    const auto failing = sq::compose::detail::compare_sets(a_fails, age(), pair_slots(),
                                                           pair_constants(), false, true);
    CHECK(failing.is == Compared::different);
    CHECK(failing.changed == "a");
}

TEST_CASE("comparing the sets: a failure is kept, never shown", "[compose][inspect]") {
    using sq::compose::detail::Compared;
    const Pair throws(Pairs::throws);
    const auto first = sq::compose::detail::compare_sets(throws, age(), pair_slots(),
                                                         pair_constants(), false, true);
    CHECK(first.is == Compared::failed);
    // A failure on references ends the comparison: the constants are not
    // asked.
    CHECK(throws.calls() == 1);
    CHECK_FALSE(first.answer.has_value());
    REQUIRE(first.failure != nullptr);
    CHECK(what_of(first.failure) == "no");
    // A failure on the constants alone, kept the same way.
    const Pair on_constant(Pairs::on_constant);
    const auto second = sq::compose::detail::compare_sets(on_constant, age(), pair_slots(),
                                                          pair_constants(), false, false);
    CHECK(second.is == Compared::failed);
    REQUIRE(second.failure != nullptr);
    CHECK(what_of(second.failure) == "a is known");
}

TEST_CASE("comparing the sets: nothing learned asks once, outputs refused before the second",
          "[compose][inspect]") {
    using sq::compose::detail::Compared;
    const std::span<const std::pair<std::string, std::string>> none;
    const Probe ignores(Gives::ignores);
    const auto alone = sq::compose::detail::compare_sets(ignores, age(), none, {}, true, true);
    CHECK(alone.is == Compared::same);
    // Nothing learned: references alone, no constant to ask with.
    CHECK(ignores.calls() == 1);
    const auto *tree = alone.answer ? std::get_if<sq::expr::Tree>(&*alone.answer) : nullptr;
    REQUIRE(tree != nullptr);
    CHECK((*tree)->ToString() == "age");
    const std::array<std::pair<std::string, std::string>, 1> low{{{"low", "v0"}}};
    const StandIns one{duckdb::Value::DOUBLE(1.0)};
    const Probe outputs(Gives::outputs);
    CHECK(sq::compose::detail::compare_sets(outputs, age(), low, one, true, true).is ==
          Compared::different);
    CHECK(outputs.calls() == 1);
    // Outputs counted: the same labels under both sets are the same.
    const Probe counted(Gives::outputs);
    CHECK(sq::compose::detail::compare_sets(counted, age(), low, one, false, true).is ==
          Compared::same);
    CHECK(counted.calls() == 2);
}

TEST_CASE("comparing the sets with the answer to references given asks the constants alone",
          "[compose][inspect]") {
    using sq::compose::detail::Compared;
    const Pair pair(Pairs::plain);
    const Pair asked_first(Pairs::plain);
    const StandIns references(2);
    const Applied given = sq::compose::detail::asked(asked_first, age(), pair_slots(), references);
    const auto compared = sq::compose::detail::compare_sets(pair, age(), pair_slots(),
                                                            pair_constants(), false, true, &given);
    CHECK(compared.is == Compared::same);
    // The answer to references given: the constants alone are asked.
    CHECK(pair.calls() == 1);
    // A given answer that is no answer to these constants is different.
    const Applied other(sq::expr::column("age"));
    CHECK(sq::compose::detail::compare_sets(pair, age(), pair_slots(), pair_constants(), false,
                                            false, &other)
              .is == Compared::different);
}

namespace {

/// Return the values of `low` a probe was given after its two references,
/// each as `<type> <text>`.
std::vector<std::string> constants_given(const Probe &probe) {
    std::vector<std::string> out;
    for (const auto &value : probe.values()) {
        if (value) {
            out.push_back(value->type().ToString() + " " + value->ToString());
        }
    }
    return out;
}

/// Inspect a probe giving `low`'s expression on one column of a type, and
/// return the constants it was asked with.
std::vector<std::string> extremes_of(const duckdb::LogicalType &type) {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::expression);
    const Schema one{{.name = "n", .type = type}};
    CHECK(kind_of(probe, one, memory, connected.context()) == Kind::stable);
    return constants_given(probe);
}

} // namespace

TEST_CASE("the stronger test asks each extreme the learned type takes, in order",
          "[compose][inspect]") {
    // ASSUMPTION: the typed constant first, then NULL, 0, NaN, infinity,
    // minus infinity, the largest finite value, the empty text, each where
    // the type takes it (extreme_of).
    CHECK(extremes_of(duckdb::LogicalType::FLOAT) ==
          std::vector<std::string>{"FLOAT 1.0", "FLOAT NULL", "FLOAT 0.0", "FLOAT nan", "FLOAT inf",
                                   "FLOAT -inf", "FLOAT 3.4028235e+38"});
    CHECK(extremes_of(duckdb::LogicalType::DOUBLE) ==
          std::vector<std::string>{"DOUBLE 1.0", "DOUBLE NULL", "DOUBLE 0.0", "DOUBLE nan",
                                   "DOUBLE inf", "DOUBLE -inf", "DOUBLE 1.7976931348623157e+308"});
    CHECK(extremes_of(duckdb::LogicalType::INTEGER) ==
          std::vector<std::string>{"INTEGER 1", "INTEGER NULL", "INTEGER 0", "INTEGER 2147483647"});
    CHECK(extremes_of(duckdb::LogicalType::VARCHAR) ==
          std::vector<std::string>{"VARCHAR 1", "VARCHAR NULL", "VARCHAR "});
    CHECK(extremes_of(duckdb::LogicalType::BLOB) ==
          std::vector<std::string>{"BLOB 2001-02-01", "BLOB NULL", "BLOB "});
    CHECK(extremes_of(duckdb::LogicalType::DATE) ==
          std::vector<std::string>{"DATE 2001-02-01", "DATE NULL"});
    CHECK(extremes_of(duckdb::LogicalType::DECIMAL(4, 1)) ==
          std::vector<std::string>{"DECIMAL(4,1) 1.0", "DECIMAL(4,1) NULL", "DECIMAL(4,1) 0.0",
                                   "DECIMAL(4,1) 999.9"});
}

namespace {

/// Return what a step learns: each name and its aggregate's SQL.
Learns learns_of(std::initializer_list<std::pair<std::string_view, std::string_view>> each) {
    Learns learns;
    for (const auto &[name, sql] : each) {
        learns.push_back({.name = std::string(name), .aggregate = sq::expr::parse(sql)});
    }
    return learns;
}

} // namespace

TEST_CASE("the learned types are bound over every column reaching the step", "[compose][inspect]") {
    const Connected connected;
    const Pass pass;
    using sq::compose::detail::learned_types;
    // An aggregate over another column binds; types in the slots' order.
    const auto types =
        learned_types(pass, reaching().front(), reaching(),
                      learns_of({{"low", "min(age)"}, {"n", "count(city)"}, {"top", "max(city)"}}),
                      connected.context());
    REQUIRE(types.has_value());
    CHECK(types.value_or(std::vector<duckdb::LogicalType>{}) ==
          std::vector<duckdb::LogicalType>{duckdb::LogicalType::DOUBLE, duckdb::LogicalType::BIGINT,
                                           duckdb::LogicalType::VARCHAR});
    // A column not among those reaching it is added, with its type.
    const Field z{.name = "z", .type = duckdb::LogicalType::INTEGER};
    const auto added =
        learned_types(pass, z, reaching(), learns_of({{"low", "min(z)"}}), connected.context());
    REQUIRE(added.has_value());
    CHECK(added.value_or(std::vector<duckdb::LogicalType>{}) ==
          std::vector<duckdb::LogicalType>{duckdb::LogicalType::INTEGER});
    // Nothing learned: no type.
    const auto none = learned_types(pass, z, reaching(), {}, connected.context());
    REQUIRE(none.has_value());
    CHECK(none.value_or(std::vector<duckdb::LogicalType>{duckdb::LogicalType::SQLNULL}).empty());
    // An aggregate DuckDB does not bind: nothing.
    CHECK_FALSE(learned_types(pass, z, reaching(), learns_of({{"low", "min(nowhere)"}}),
                              connected.context())
                    .has_value());
}

TEST_CASE("a declared dynamic step is asked its typed constants twice, as values",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    Probe probe(Gives::expression, Kind::dynamic, "dynamic()");
    probe.users();
    sq::compose::check_dynamic(probe, reaching(), memory, connected.context());
    // Twice, each time the DOUBLE constant as a value.
    CHECK(probe.calls() == 2);
    CHECK(constants_given(probe) == std::vector<std::string>{"DOUBLE 1.0", "DOUBLE 1.0"});
    CHECK(probe.as_values() == std::vector<bool>{true, true});
    // Remembered by its identity, under a key of its own.
    CHECK(memory.size() == 1);
    CHECK_FALSE(memory.recall("dynamic()").has_value());
    sq::compose::check_dynamic(probe, reaching(), memory, connected.context());
    CHECK(probe.calls() == 2);
}

TEST_CASE("a declared dynamic step answering its constants twice differently is refused",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    Probe probe(Gives::alternates, Kind::dynamic, "alternates()");
    probe.users();
    CHECK_THROWS_AS(sq::compose::check_dynamic(probe, reaching(), memory, connected.context()),
                    sq::step::Nondeterministic);
    CHECK(memory.size() == 0);
    // Failing once and not again is no deterministic answer either; failing
    // both times is one answer.
    Probe once(Gives::raises_once, Kind::dynamic, "once()");
    CHECK_THROWS_AS(sq::compose::check_dynamic(once, reaching(), memory, connected.context()),
                    sq::step::Nondeterministic);
    Probe throws(Gives::throws, Kind::dynamic, "throws()");
    sq::compose::check_dynamic(throws, reaching(), memory, connected.context());
    CHECK(throws.calls() == 2);
    CHECK(memory.size() == 1);
}

TEST_CASE("a declared dynamic step is not asked when nothing can be", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    // No column reaches it.
    const Probe alone(Gives::alternates, Kind::dynamic, "alone()");
    sq::compose::check_dynamic(alone, {}, memory, connected.context());
    CHECK(alone.calls() == 0);
    // Its aggregates do not bind, or its to_learn fails: learning raises it.
    Probe unbound(Gives::alternates, Kind::dynamic, "unbound()");
    unbound.unbound();
    sq::compose::check_dynamic(unbound, reaching(), memory, connected.context());
    CHECK(unbound.calls() == 0);
    Probe unlearnable(Gives::alternates, Kind::dynamic, "unlearnable()");
    unlearnable.unlearnable();
    sq::compose::check_dynamic(unlearnable, reaching(), memory, connected.context());
    CHECK(unlearnable.calls() == 0);
    // Nothing asked, nothing remembered: asked again next time.
    CHECK(memory.size() == 0);
    // With no identity, asked each time, never remembered.
    const Probe nameless(Gives::expression, Kind::dynamic);
    sq::compose::check_dynamic(nameless, reaching(), memory, connected.context());
    sq::compose::check_dynamic(nameless, reaching(), memory, connected.context());
    CHECK(nameless.calls() == 4);
    CHECK(memory.size() == 0);
}

TEST_CASE("an answer built on a learn stage is read as the inspection's slots",
          "[compose][inspect]") {
    const std::array<std::string, 2> slots{"v3", "v5"};
    const StandIns none;
    const auto inspected = [&](sq::expr::Tree tree) {
        return sq::compose::detail::as_inspected(Applied(std::move(tree)), "s2_learn", slots);
    };
    using sq::compose::detail::same_output;
    // The k-th slot of the stage reads as v<k>, its alias kept.
    auto aliased = slot_ref("s2_learn", "v5");
    aliased->SetAlias(duckdb::Identifier("top"));
    auto expected = slot_ref("learn", "v1");
    expected->SetAlias(duckdb::Identifier("top"));
    const bool kept = same_output(inspected(minus(std::move(aliased))), none,
                                  Applied(minus(std::move(expected))), none);
    CHECK(kept);
    CHECK(same_output(inspected(minus(slot_ref("s2_learn", "v3"))), none,
                      Applied(minus(slot_ref("learn", "v0"))), none));
    // Another stage, a slot not among those given and a name of three parts
    // are left as they are.
    CHECK(same_output(inspected(minus(slot_ref("s1_learn", "v3"))), none,
                      Applied(minus(slot_ref("s1_learn", "v3"))), none));
    CHECK(same_output(inspected(minus(slot_ref("s2_learn", "v4"))), none,
                      Applied(minus(slot_ref("s2_learn", "v4"))), none));
    const auto three = [] {
        std::vector<duckdb::Identifier> names{
            duckdb::Identifier("s"), duckdb::Identifier("s2_learn"), duckdb::Identifier("v3")};
        return minus(duckdb::make_uniq<duckdb::ColumnRefExpression>(std::move(names)));
    };
    CHECK(same_output(inspected(three()), none, Applied(three()), none));
    // Outputs keep their labels and categories, each expression read so.
    std::vector<Output> outputs;
    outputs.push_back({.label = "a", .expression = slot_ref("s2_learn", "v3")});
    outputs.push_back({.label = "b", .expression = slot_ref("s2_learn", "v5"), .category = true});
    std::vector<Output> read;
    read.push_back({.label = "a", .expression = slot_ref("learn", "v0")});
    read.push_back({.label = "b", .expression = slot_ref("learn", "v1"), .category = true});
    const bool each = same_output(
        sq::compose::detail::as_inspected(Applied(std::move(outputs)), "s2_learn", slots), none,
        Applied(std::move(read)), none);
    CHECK(each);
}

TEST_CASE("every slot takes the extreme its type allows", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Pair pair(Pairs::plain);
    CHECK(kind_of(pair, reaching(), memory, connected.context()) == Kind::stable);
    // b, the second slot: references twice, its own constant (slot 1, so 2),
    // then each extreme of a DOUBLE.
    CHECK(pair.given_b() == std::vector<std::string>{"reference", "reference", "DOUBLE 2.0",
                                                     "DOUBLE NULL", "DOUBLE 0.0", "DOUBLE nan",
                                                     "DOUBLE inf", "DOUBLE -inf",
                                                     "DOUBLE 1.7976931348623157e+308"});
}

TEST_CASE("a user's step declared static is refused naming the value that alone changes it",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Pair on_b(Pairs::on_b, Kind::stable);
    try {
        (void)kind_of(on_b, reaching(), memory, connected.context());
        FAIL("kind_of trusted a declaration b's constant contradicts");
    } catch (const sq::step::NeedsLearned &needs) {
        CHECK(needs.name() == "b");
    }
    // No value alone changes it: the first is named.
    const Pair on_both(Pairs::on_both, Kind::stable);
    try {
        (void)kind_of(on_both, reaching(), memory, connected.context());
        FAIL("kind_of trusted a declaration both constants contradict");
    } catch (const sq::step::NeedsLearned &needs) {
        CHECK(needs.name() == "a");
    }
}

TEST_CASE("the column inspected keeps its type", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::expression);
    REQUIRE(kind_of(probe, reaching(), memory, connected.context()) == Kind::stable);
    CHECK(probe.seen_type() == duckdb::LogicalType::DOUBLE);
}

TEST_CASE("an undeclared step learning nothing is asked once", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    Probe probe(Gives::ignores);
    probe.learns_nothing();
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::stable);
    // Nothing learned and nothing read: references once, no doubt to repeat.
    CHECK(probe.calls() == 1);
}

TEST_CASE("a step whose to_learn fails is dynamic, its to_apply never asked",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    Probe probe(Gives::expression);
    probe.unlearnable();
    CHECK(kind_of(probe, reaching(), memory, connected.context()) == Kind::dynamic);
    CHECK(probe.calls() == 0);
}

TEST_CASE("a step answering the references, then failing on them, is refused",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::raises_second, std::nullopt, "raises_second()");
    CHECK_THROWS_AS(kind_of(probe, reaching(), memory, connected.context()),
                    sq::step::Nondeterministic);
    // References, then the repeat at once (the first answer read low), which
    // fails: refused before the constants.
    CHECK(probe.calls() == 2);
}

TEST_CASE("an inspection and a declaration's check are remembered apart", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    // An inspection, under the identity itself.
    const Probe inspected(Gives::needs_the_value, std::nullopt, "same()");
    CHECK(kind_of(inspected, reaching(), memory, connected.context()) == Kind::dynamic);
    CHECK(memory.recall("same()") == Kind::dynamic);
    // A user's honest declaration of the same identity is checked on its
    // own, never answered from the inspection.
    Probe declared(Gives::expression, Kind::stable, "same()");
    declared.users();
    CHECK(kind_of(declared, reaching(), memory, connected.context()) == Kind::stable);
    CHECK(declared.calls() == 9);
    CHECK(memory.size() == 2);
    CHECK(memory.recall("same()") == Kind::dynamic);
    // And an undeclared step after it takes the inspection's answer.
    const Probe again(Gives::expression, std::nullopt, "same()");
    CHECK(kind_of(again, reaching(), memory, connected.context()) == Kind::dynamic);
    CHECK(again.calls() == 0);
}

namespace {

/// A step declared dynamic whose `to_apply` gives the answers it is given,
/// in turn.
class Scripted final : public sq::step::Step {
public:
    explicit Scripted(std::vector<std::function<Applied()>> answers)
        : answers_(std::move(answers)) {}

    [[nodiscard]] std::string name() const override { return "scripted"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        return {schema.front().name};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        std::vector<sq::expr::Tree> args;
        args.push_back(sq::expr::column(x.name));
        Learns learns;
        learns.push_back({.name = "low", .aggregate = sq::expr::call("min", std::move(args))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)x;
        (void)learned;
        return answers_.at(calls_++ % answers_.size())();
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::dynamic; }

    [[nodiscard]] bool built_in() const override { return false; }

private:
    std::vector<std::function<Applied()>> answers_;
    mutable std::size_t calls_ = 0;
};

/// Return whether a declared dynamic step giving these two answers in turn
/// passes its repeat.
bool repeats(std::function<Applied()> one, std::function<Applied()> two) {
    const Connected connected;
    Inspections memory;
    const Scripted step({std::move(one), std::move(two)});
    try {
        sq::compose::check_dynamic(step, reaching(), memory, connected.context());
        return true;
    } catch (const sq::step::Nondeterministic &) {
        return false;
    }
}

/// Return outputs of `age`, one a label and its category.
std::function<Applied()> outputs_of(std::vector<std::pair<std::string, bool>> labels,
                                    std::string column = "age") {
    return [labels = std::move(labels), column = std::move(column)] {
        std::vector<Output> out;
        for (const auto &[label, category] : labels) {
            out.push_back(
                {.label = label, .expression = sq::expr::column(column), .category = category});
        }
        return Applied(std::move(out));
    };
}

/// Return an expression of one SQL text.
std::function<Applied()> tree_of(std::string sql) {
    return [sql = std::move(sql)] { return Applied(sq::expr::parse(sql)); };
}

} // namespace

TEST_CASE("a declared dynamic step's two answers are compared output by output",
          "[compose][inspect]") {
    CHECK(repeats(tree_of("age + 1"), tree_of("age + 1")));
    CHECK_FALSE(repeats(tree_of("age + 1"), tree_of("age + 2")));
    CHECK_FALSE(repeats(tree_of("age"), outputs_of({{"a", false}})));
    CHECK(
        repeats(outputs_of({{"a", false}, {"b", true}}), outputs_of({{"a", false}, {"b", true}})));
    CHECK_FALSE(repeats(outputs_of({{"a", false}}), outputs_of({{"a", false}, {"b", false}})));
    CHECK_FALSE(
        repeats(outputs_of({{"a", false}, {"b", true}}), outputs_of({{"a", false}, {"c", true}})));
    CHECK_FALSE(
        repeats(outputs_of({{"a", false}, {"b", true}}), outputs_of({{"a", false}, {"b", false}})));
    CHECK_FALSE(repeats(outputs_of({{"a", false}}), outputs_of({{"a", false}}, "city")));
    // A constant of the step's own is compared as it is: 1.0 is the
    // stand-in's value, never read as it.
    CHECK_FALSE(repeats(tree_of("age - 1.0"), tree_of("age - 2.0")));
}

TEST_CASE("a step is inspected on the first column it reads, with that column's type",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    Probe probe(Gives::expression);
    probe.reads_last();
    REQUIRE(kind_of(probe, reaching(), memory, connected.context()) == Kind::stable);
    CHECK(probe.seen() == "city");
    CHECK(probe.seen_type() == duckdb::LogicalType::VARCHAR);
}

TEST_CASE("a declared static step is refused naming the first value that alone changes it",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    // Both a's and b's constants alone change it: a, the first.
    const Pair on_either(Pairs::on_either, Kind::stable);
    try {
        (void)kind_of(on_either, reaching(), memory, connected.context());
        FAIL("kind_of trusted a declaration either constant contradicts");
    } catch (const sq::step::NeedsLearned &needs) {
        CHECK(needs.name() == "a");
    }
    // A failure on a's constant alone names a, before b, which changes it.
    const Pair a_fails(Pairs::a_fails, Kind::stable);
    try {
        (void)kind_of(a_fails, reaching(), memory, connected.context());
        FAIL("kind_of trusted a declaration the constants contradict");
    } catch (const sq::step::NeedsLearned &needs) {
        CHECK(needs.name() == "a");
    }
}

TEST_CASE("a declared dynamic step is given every learned value as a value", "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Pair pair(Pairs::plain, Kind::dynamic);
    sq::compose::check_dynamic(pair, reaching(), memory, connected.context());
    CHECK(pair.given_b() == std::vector<std::string>{"DOUBLE 2.0", "DOUBLE 2.0"});
}

TEST_CASE("a declared dynamic step answering, then failing on, the same values is refused",
          "[compose][inspect]") {
    const Connected connected;
    Inspections memory;
    const Probe probe(Gives::raises_second, Kind::dynamic, "raises_second()");
    CHECK_THROWS_AS(sq::compose::check_dynamic(probe, reaching(), memory, connected.context()),
                    sq::step::Nondeterministic);
    CHECK(memory.size() == 0);
}

// Mull's replacement of a call by 42 (#126, Task 11's review): no limit on
// what a step learns (ADR 0098), so a step learning 43 or 44 values makes
// 42 shorter than its slots.

namespace {

/// A step learning `n` values of its column: `l0` to `l41` the minimum of
/// `age` (DOUBLE), `l42` the count of `city` (BIGINT), `l43` its maximum
/// (VARCHAR); `to_apply` gives the column minus `l42`, or the column alone
/// when the value it branches on is a constant.
class Many final : public sq::step::Step {
public:
    explicit Many(std::size_t n, std::optional<std::size_t> branch = std::nullopt,
                  std::optional<Kind> declared = std::nullopt)
        : n_(n), branch_(branch), declared_(declared) {}

    [[nodiscard]] std::string name() const override { return "many"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        return {schema.front().name};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        (void)x;
        Learns learns;
        for (std::size_t k = 0; k < n_; ++k) {
            const auto *sql = k < 42 ? "min(age)" : k == 42 ? "count(city)" : "max(city)";
            learns.push_back({.name = name_of(k), .aggregate = sq::expr::parse(sql)});
        }
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        if (branch_ && learned.value(name_of(*branch_)) != nullptr) {
            return sq::expr::column(x.name);
        }
        std::vector<sq::expr::Tree> args;
        args.push_back(sq::expr::column(x.name));
        args.push_back(learned[name_of(42)].Copy());
        return sq::expr::call("-", std::move(args));
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return declared_; }

    [[nodiscard]] bool built_in() const override { return false; }

    /// Return the slots of its values: `l<k>` in `v<k>`.
    [[nodiscard]] std::vector<std::pair<std::string, std::string>> slots() const {
        std::vector<std::pair<std::string, std::string>> out;
        out.reserve(n_);
        for (std::size_t k = 0; k < n_; ++k) {
            out.emplace_back(name_of(k), "v" + std::to_string(k));
        }
        return out;
    }

    /// Return the name of its k-th value.
    /// @param k The slot.
    /// @return `l<k>`.
    [[nodiscard]] static std::string name_of(std::size_t k) { return "l" + std::to_string(k); }

private:
    std::size_t n_;
    std::optional<std::size_t> branch_;
    std::optional<Kind> declared_;
};

/// Return a step's learned types on `age`, none when they do not bind.
std::vector<duckdb::LogicalType> types_of(const Many &step, const Connected &connected) {
    return sq::compose::detail::learned_types(step, reaching().front(), reaching(),
                                              step.to_learn(reaching().front()),
                                              connected.context())
        .value_or(std::vector<duckdb::LogicalType>{});
}

} // namespace

TEST_CASE("a step learning more than 42 values has every slot's type", "[compose][inspect]") {
    const Connected connected;
    for (const std::size_t n : {std::size_t{43}, std::size_t{44}}) {
        const auto types = types_of(Many(n), connected);
        REQUIRE(types.size() == n);
        CHECK(types.at(0) == duckdb::LogicalType::DOUBLE);
        CHECK(types.at(41) == duckdb::LogicalType::DOUBLE);
        CHECK(types.at(42) == duckdb::LogicalType::BIGINT);
        if (n == 44) {
            CHECK(types.at(43) == duckdb::LogicalType::VARCHAR);
        }
    }
}

TEST_CASE("a step learning more than 42 values is inspected on every slot", "[compose][inspect]") {
    const Connected connected;
    // The column minus its 43rd value: one output under references and
    // under constants, so static.
    const Many many(43);
    const auto constants = sq::compose::detail::typed_stand_ins(types_of(many, connected));
    const auto compared = sq::compose::detail::compare_sets(many, reaching().front(), many.slots(),
                                                            constants, true, true);
    CHECK(compared.is == sq::compose::detail::Compared::same);
    Inspections memory;
    CHECK(kind_of(many, reaching(), memory, connected.context()) == Kind::stable);
}

TEST_CASE("a step learning more than 42 values is named by its last value when that changes it",
          "[compose][inspect]") {
    const Connected connected;
    // Branching on the 43rd value alone: comparing the sets names it.
    const Many last(43, 42);
    const auto constants = sq::compose::detail::typed_stand_ins(types_of(last, connected));
    const auto compared = sq::compose::detail::compare_sets(last, reaching().front(), last.slots(),
                                                            constants, false, true);
    CHECK(compared.is == sq::compose::detail::Compared::different);
    CHECK(compared.changed == "l42");
    // Declared static, it is refused naming the value: the 43rd, or the
    // 44th when the answer reads the 43rd and branches on the 44th.
    Inspections memory;
    for (const std::size_t n : {std::size_t{43}, std::size_t{44}}) {
        const Many lying(n, n - 1, Kind::stable);
        try {
            (void)kind_of(lying, reaching(), memory, connected.context());
            FAIL("kind_of trusted a declaration the last value contradicts");
        } catch (const sq::step::NeedsLearned &needs) {
            CHECK(needs.name() == Many::name_of(n - 1));
        }
    }
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
