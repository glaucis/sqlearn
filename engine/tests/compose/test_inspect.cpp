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
#include "duckdb/common/types.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cstddef>
#include <exception>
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
    interrupts,      ///< DuckDB's interrupt.
    stops,           ///< A stop the bindings raise for Python's KeyboardInterrupt.
    exhausts         ///< Memory running out.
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
        case Gives::needs_the_value:
            if (learned.value("low") == nullptr) {
                throw std::runtime_error("low is not known yet");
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

    [[nodiscard]] std::optional<std::string> identity() const override { return identity_; }

    /// Return how many times `to_apply` was called.
    [[nodiscard]] std::size_t calls() const { return calls_; }

    /// Return the column `to_apply` was last given.
    [[nodiscard]] const std::string &seen() const { return seen_; }

    /// Have `to_apply` empty a memory, as a session reset in its midst does.
    void resets(Inspections &memory) { resets_ = &memory; }

private:
    Inspections *resets_ = nullptr;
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

/// The columns reaching a step: `age` and `city`.
Schema reaching() {
    return {{.name = "age", .type = duckdb::LogicalType::DOUBLE},
            {.name = "city", .type = duckdb::LogicalType::VARCHAR}};
}

} // namespace

TEST_CASE("a declared step is trusted, not inspected", "[compose][inspect]") {
    Inspections memory;
    const Probe stable(Gives::throws, Kind::stable, "probe()");
    CHECK(kind_of(stable, reaching(), memory) == Kind::stable);
    CHECK(stable.calls() == 0);
    const Probe dynamic(Gives::expression, Kind::dynamic, "probe()");
    CHECK(kind_of(dynamic, reaching(), memory) == Kind::dynamic);
    CHECK(dynamic.calls() == 0);
}

TEST_CASE("one expression back is a static step", "[compose][inspect]") {
    Inspections memory;
    const Probe probe(Gives::expression);
    CHECK(kind_of(probe, reaching(), memory) == Kind::stable);
    CHECK(probe.calls() == 1);
    // The first column the step reads.
    CHECK(probe.seen() == "age");
}

TEST_CASE("a step reading no column is inspected on a column named x", "[compose][inspect]") {
    Inspections memory;
    const Probe probe(Gives::expression);
    CHECK(kind_of(probe, {}, memory) == Kind::stable);
    CHECK(probe.seen() == "x");
}

TEST_CASE("a mapping or pairs back is a dynamic step, even with fixed names",
          "[compose][inspect]") {
    Inspections memory;
    const Probe probe(Gives::outputs);
    CHECK(kind_of(probe, reaching(), memory) == Kind::dynamic);
}

TEST_CASE("a to_apply that throws on a placeholder is a dynamic step", "[compose][inspect]") {
    Inspections memory;
    const Probe needs(Gives::needs_the_value);
    CHECK(kind_of(needs, reaching(), memory) == Kind::dynamic);
    const Probe throws(Gives::throws);
    CHECK(kind_of(throws, reaching(), memory) == Kind::dynamic);
}

TEST_CASE("an inspection is remembered by identity", "[compose][inspect]") {
    Inspections memory;
    const Probe probe(Gives::needs_the_value, std::nullopt, "probe(cols='age')");
    for (int time = 0; time < 3; ++time) {
        CHECK(kind_of(probe, reaching(), memory) == Kind::dynamic);
    }
    CHECK(probe.calls() == 1);
    // Another step of the same identity takes the remembered answer.
    const Probe same(Gives::expression, std::nullopt, "probe(cols='age')");
    CHECK(kind_of(same, reaching(), memory) == Kind::dynamic);
    CHECK(same.calls() == 0);
    // Emptied, the memory inspects again.
    memory.clear();
    CHECK(kind_of(probe, reaching(), memory) == Kind::dynamic);
    CHECK(probe.calls() == 2);
}

TEST_CASE("an inspection started before a reset stores nothing in the new session",
          "[compose][inspect]") {
    Inspections memory;
    Probe probe(Gives::needs_the_value, std::nullopt, "probe(cols='age')");
    probe.resets(memory);
    // The answer is right for the step, and kept from the session it came
    // from alone: the memory the reset emptied stays empty.
    CHECK(kind_of(probe, reaching(), memory) == Kind::dynamic);
    CHECK(memory.size() == 0);
    CHECK_FALSE(memory.recall("probe(cols='age')").has_value());
    // The next inspection, in the new session, is remembered.
    const Probe again(Gives::needs_the_value, std::nullopt, "probe(cols='age')");
    CHECK(kind_of(again, reaching(), memory) == Kind::dynamic);
    CHECK(memory.size() == 1);
}

TEST_CASE("a step with no identity is inspected each time", "[compose][inspect]") {
    Inspections memory;
    const Probe probe(Gives::expression);
    for (int time = 0; time < 3; ++time) {
        CHECK(kind_of(probe, reaching(), memory) == Kind::stable);
    }
    CHECK(probe.calls() == 3);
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
    Inspections memory;
    const Probe interrupted(Gives::interrupts, std::nullopt, "interrupted()");
    CHECK_THROWS_AS(kind_of(interrupted, reaching(), memory), duckdb::InterruptException);
    const Probe stopped(Gives::stops, std::nullopt, "stopped()");
    try {
        (void)kind_of(stopped, reaching(), memory);
        FAIL("kind_of did not let the stop through");
    } catch (const sq::core::Stop &stop) {
        // What the bindings stopped with is kept, to be raised again.
        CHECK_THROWS_AS(std::rethrow_exception(stop.inner()), std::runtime_error);
    }
    const Probe exhausted(Gives::exhausts, std::nullopt, "exhausted()");
    CHECK_THROWS_AS(kind_of(exhausted, reaching(), memory), std::bad_alloc);
    CHECK(memory.size() == 0);
    // Asked again, each is inspected again, never answered from memory.
    CHECK_THROWS_AS(kind_of(stopped, reaching(), memory), sq::core::Stop);
    CHECK(stopped.calls() == 2);
}

TEST_CASE("a step learning finds dynamic is applied as it learned, its inspection kept",
          "[compose][inspect]") {
    // Nothing in its run reads it, so learning asks its to_apply on the real
    // columns, with references, and records what it found for apply; the
    // inspection's memory, keyed by class and settings, keeps its answer.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const auto input = sq::compose::input(con, "SELECT 1.0 AS age, 'a' AS city");
    Inspections memory;
    const Choosy choosy;
    REQUIRE(kind_of(choosy, reaching(), memory) == Kind::stable);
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
    CHECK(kind_of(choosy, reaching(), memory) == Kind::stable);
}
