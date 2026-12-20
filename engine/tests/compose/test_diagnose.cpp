/// @file
/// The diagnosis (spec §4.4.1, ADR 0075): after DuckDB failed a run, the
/// chain is run again cut short, one step longer at a time, and the first
/// step whose own stages fail is named; a step's own method that raised is
/// named where it is called; an interrupt during the reruns stops it.
#include "compose/compose.hpp"
#include "compose/diagnose.hpp"
#include "compose/stages.hpp"

#include "core/error.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include "duckdb/common/enum_util.hpp" // IWYU pragma: keep
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/exception/binder_exception.hpp"
#include "duckdb/common/exception/conversion_exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/types/vector.hpp"
#include "duckdb/common/unique_ptr.hpp" // IWYU pragma: keep
#include "duckdb/common/vector.hpp"     // IWYU pragma: keep
#include "duckdb/execution/expression_executor_state.hpp"
#include "duckdb/function/function.hpp"
#include "duckdb/function/scalar_function.hpp"
#include "duckdb/main/client_config.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/main/settings.hpp"
#include "duckdb/main/user_settings.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/parsed_data/create_scalar_function_info.hpp"
#include "duckdb/parser/parser.hpp"
#include "duckdb/parser/parser_options.hpp"
#include "duckdb/parser/sql_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <format>
#include <functional>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::compose::Input;
using sq::compose::Inspections;
using sq::core::StepError;
using sq::step::Applied;
using sq::step::Field;
using sq::step::Kind;
using sq::step::Learned;
using sq::step::Learns;
using sq::step::Schema;

/// Two text columns: `num` holds numbers, `word` does not.
constexpr std::string_view words = "SELECT * FROM (VALUES ('1', 'one'), ('2', 'two')) t(num, word)";

/// The same columns, every value a number.
constexpr std::string_view numbers = "SELECT * FROM (VALUES ('1', '3'), ('2', '4')) t(num, word)";

/// A declared static step reading one column, learning the largest value of
/// it cast to DOUBLE (which fails while running on a text that is no
/// number), and applying the column as it is. It counts its `to_learn`
/// calls, and interrupts its connection on each past `interrupt_after`.
class Casting final : public sq::step::Step {
public:
    Casting(std::string name, std::string column)
        : name_(std::move(name)), column_(std::move(column)) {}

    [[nodiscard]] std::string name() const override { return name_; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {column_};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        ++calls_;
        if (interrupt_after_ && calls_ > *interrupt_after_ && con_ != nullptr) {
            con_->Interrupt();
        }
        if (raise_) {
            try {
                throw std::runtime_error("the step's own error");
            } catch (const std::exception &) {
                throw sq::step::Raised("to_learn", "ValueError", "no such thing",
                                       std::current_exception());
            }
        }
        std::vector<sq::expr::Tree> cast;
        cast.push_back(duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::DOUBLE,
                                                                 sq::expr::column(x.name)));
        Learns learns;
        learns.push_back({.name = "high", .aggregate = sq::expr::call("max", std::move(cast))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        return sq::select::Selector::cols({column_});
    }

    /// A user's step: its failure is its own.
    [[nodiscard]] bool built_in() const override { return false; }

    /// Interrupt a connection on each `to_learn` call past this many, the
    /// count started again.
    void interrupt(duckdb::Connection &con, std::size_t after) {
        con_ = &con;
        interrupt_after_ = after;
        calls_ = 0;
    }

    /// Raise from `to_learn`, as a Python step's own code would.
    void raise() { raise_ = true; }

    /// Return the `to_learn` calls counted.
    [[nodiscard]] std::size_t calls() const { return calls_; }

private:
    std::string name_;
    std::string column_;
    std::optional<std::size_t> interrupt_after_;
    duckdb::Connection *con_ = nullptr;
    bool raise_ = false;
    mutable std::size_t calls_ = 0;
};

/// A user's step declared static reading one column: it learns the column's
/// largest value as it is, or nothing (learning, or saying it learns
/// nothing), and applies the column, `'n' || x`, or `CAST(x AS DOUBLE)`.
class Shaped final : public sq::step::Step {
public:
    /// What it learns.
    enum class Learns : std::uint8_t { largest, nothing, none_at_all };
    /// What it applies.
    enum class Applies : std::uint8_t { column, text, number };

    Shaped(std::string name, std::string column, Learns learns, Applies applies)
        : name_(std::move(name)), column_(std::move(column)), learns_(learns), applies_(applies) {}

    [[nodiscard]] std::string name() const override { return name_; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {column_};
    }

    [[nodiscard]] sq::step::Learns to_learn(const Field &x) const override {
        sq::step::Learns learns;
        if (learns_ == Learns::largest) {
            std::vector<sq::expr::Tree> args;
            args.push_back(sq::expr::column(x.name));
            learns.push_back({.name = "high", .aggregate = sq::expr::call("max", std::move(args))});
        }
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        if (applies_ == Applies::text) {
            std::vector<sq::expr::Tree> args;
            args.push_back(sq::expr::constant(duckdb::Value("n")));
            args.push_back(sq::expr::column(x.name));
            return sq::expr::call("||", std::move(args));
        }
        if (applies_ == Applies::number) {
            return duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::DOUBLE,
                                                             sq::expr::column(x.name));
        }
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return learns_ != Learns::none_at_all; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        return sq::select::Selector::cols({column_});
    }

    [[nodiscard]] bool built_in() const override { return false; }

private:
    std::string name_;
    std::string column_;
    Learns learns_;
    Applies applies_;
};

/// A user's step declared dynamic that keeps its inputs, reading one column,
/// learning nothing and applying the column as it is.
class Keeper final : public sq::step::Step {
public:
    explicit Keeper(std::string column) : column_(std::move(column)) {}

    [[nodiscard]] std::string name() const override { return "keeper"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {column_};
    }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        return sq::select::Selector::cols({column_});
    }

    [[nodiscard]] sq::step::Learns to_learn(const Field &x) const override {
        (void)x;
        return {};
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::dynamic; }

    [[nodiscard]] bool keeps_inputs() const override { return true; }

    [[nodiscard]] bool built_in() const override { return false; }

private:
    std::string column_;
};

/// A user's step reading `num` that learns `max(<function>(num))`, the
/// function one the test registers (`flaky` unless named), and applies the
/// column as it is.
class Flaky final : public sq::step::Step {
public:
    explicit Flaky(std::string function = "flaky") : function_(std::move(function)) {}

    [[nodiscard]] std::string name() const override { return "flaky"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {"num"};
    }

    [[nodiscard]] sq::step::Learns to_learn(const Field &x) const override {
        std::vector<sq::expr::Tree> inner;
        inner.push_back(sq::expr::column(x.name));
        std::vector<sq::expr::Tree> outer;
        outer.push_back(sq::expr::call(function_, std::move(inner)));
        sq::step::Learns learns;
        learns.push_back({.name = "high", .aggregate = sq::expr::call("max", std::move(outer))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        return sq::select::Selector::cols({"num"});
    }

    [[nodiscard]] bool built_in() const override { return false; }

private:
    std::string function_;
};

/// A step learning nothing whose columns cannot be asked of it while `num`
/// reaches it: its `inputs` raise; else it reads none.
class Unasked final : public sq::step::Step {
public:
    [[nodiscard]] std::string name() const override { return "unasked"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        if (std::ranges::any_of(schema, [](const Field &field) { return field.name == "num"; })) {
            throw StepError("unasked cannot say.", "num reaches it.", "none.", "unasked", 0);
        }
        return {};
    }

    [[nodiscard]] sq::step::Learns to_learn(const Field &x) const override {
        (void)x;
        return {};
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return false; }

    [[nodiscard]] bool built_in() const override { return false; }
};

/// A built-in step reading one column, learning either the largest value
/// of a function DuckDB does not have, which DuckDB refuses while building
/// the statement (sqlearn's bug), or the largest value cast to DOUBLE, which
/// fails while running on a text that is no number (the data's).
class Boom final : public sq::step::Step {
public:
    /// How its learning fails.
    enum class Fails : unsigned char {
        building, ///< a function DuckDB does not have
        on_data,  ///< a cast of the column to DOUBLE
    };

    Boom(std::string column, Fails fails) : column_(std::move(column)), fails_(fails) {}

    [[nodiscard]] std::string name() const override { return "boom"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {column_};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        std::vector<sq::expr::Tree> inner;
        if (fails_ == Fails::building) {
            std::vector<sq::expr::Tree> args;
            args.push_back(sq::expr::column(x.name));
            inner.push_back(sq::expr::call("no_such_function", std::move(args)));
        } else {
            inner.push_back(duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::DOUBLE,
                                                                      sq::expr::column(x.name)));
        }
        Learns learns;
        learns.push_back({.name = "high", .aggregate = sq::expr::call("max", std::move(inner))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        return sq::select::Selector::cols({column_});
    }

    [[nodiscard]] std::string call() const override {
        return std::format("sq.test.boom(cols='{}')", column_);
    }

private:
    std::string column_;
    Fails fails_;
};

/// A step learning nothing that reads its columns and applies each as it
/// is, as a DOUBLE (which fails while running on a text that is no number),
/// or as the next value of the sequence `capped` (which fails while running
/// past its last value, on nothing of the data's); built-in or a user's.
class Applying final : public sq::step::Step {
public:
    /// What its apply gives a column.
    enum class Gives : unsigned char {
        same,     ///< the column itself
        a_double, ///< the column cast to DOUBLE
        sequence, ///< nextval('capped')
    };

    Applying(std::string name, std::vector<std::string> columns, Gives gives, bool built_in)
        : name_(std::move(name)), columns_(std::move(columns)), gives_(gives), built_in_(built_in) {
    }

    [[nodiscard]] std::string name() const override { return name_; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return columns_;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        (void)x;
        return {};
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        switch (gives_) {
        case Gives::same:
            break;
        case Gives::a_double:
            return duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::DOUBLE,
                                                             sq::expr::column(x.name));
        case Gives::sequence: {
            std::vector<sq::expr::Tree> args;
            args.push_back(sq::expr::constant(duckdb::Value("capped")));
            return sq::expr::call("nextval", std::move(args));
        }
        }
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return false; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }

    [[nodiscard]] bool built_in() const override { return built_in_; }

    [[nodiscard]] std::string call() const override { return "sq.test." + name_ + "()"; }

private:
    std::string name_;
    std::vector<std::string> columns_;
    Gives gives_;
    bool built_in_;
};

/// Diagnose an apply of a chain of steps that learn nothing.
/// @param run Whether to run the chain cut short, else bind it alone.
void diagnose(duckdb::Connection &con, std::string_view sql,
              const std::vector<const sq::step::Step *> &steps, bool run) {
    const Input input = sq::compose::input(con, sql);
    const std::vector<sq::step::Values> values(steps.size());
    Inspections memory;
    sq::compose::diagnose_apply(con, input, steps, values, &memory, {}, run);
}

/// Learn a chain of one built-in step and return the internal error it
/// raises.
/// @return The error; fails the test when learning succeeds or raises
///     anything else.
sq::core::Error internal_error(duckdb::Connection &con, std::string_view sql,
                               const sq::step::Step &step) {
    const Input input = sq::compose::input(con, sql);
    Inspections memory;
    const std::vector<const sq::step::Step *> steps{&step};
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
    } catch (const sq::core::Error &error) {
        return error;
    }
    FAIL("learn did not raise an internal error");
    return {"", "", ""};
}

/// Learn a chain and return its refusal.
/// @return The error; fails the test when learning succeeds.
StepError refusal(duckdb::Connection &con, std::string_view sql,
                  const std::vector<const sq::step::Step *> &steps) {
    const Input input = sq::compose::input(con, sql);
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
    } catch (const StepError &error) {
        return error;
    }
    FAIL("learn did not refuse");
    return {"", "", "", "", 0};
}

} // namespace

TEST_CASE("the step whose prefix first fails is the one named", "[compose][diagnose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // Both learn in one run; the statement fails on the second's cast alone.
    const Casting fine("fine", "num");
    const Casting broken("broken", "word");
    const StepError second = refusal(con, words, {&fine, &broken});
    CHECK(std::string(second.what()) == "broken (step 2) fails while running.");
    CHECK(second.step() == "broken");
    CHECK(second.position() == 2);
    CHECK(second.why().starts_with("DuckDB says: Conversion Error: "));
    CHECK(second.why().find('\n') == std::string::npos);
    CHECK(second.fix() ==
          "check that the step's to_learn and to_apply suit the values in the data.");
    // Both failing, the first is named.
    const Casting first("first", "word");
    const StepError earlier = refusal(con, words, {&first, &broken});
    CHECK(earlier.step() == "first");
    CHECK(earlier.position() == 1);
}

TEST_CASE("an interrupt during the reruns stops the diagnosis", "[compose][diagnose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    Casting step("step", "word");
    const std::vector<const sq::step::Step *> steps{&step};
    Inspections memory;
    // The calls a run makes before its statement runs, counted on data that
    // learns: every call past them on the failing data is the diagnosis's.
    (void)sq::compose::learn_chain(con, sq::compose::input(con, numbers), steps, memory);
    const std::size_t before = step.calls();
    step.interrupt(con, before);
    const Input input = sq::compose::input(con, words);
    CHECK_THROWS_AS(sq::compose::learn_chain(con, input, steps, memory),
                    duckdb::InterruptException);
    CHECK(step.calls() > before);
}

TEST_CASE("a step's own raise is named, the original nested", "[compose][diagnose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    Casting step("mine", "num");
    step.raise();
    const Input input = sq::compose::input(con, numbers);
    Inspections memory;
    const std::vector<const sq::step::Step *> steps{&step};
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("learn did not refuse");
    } catch (const StepError &error) {
        CHECK(std::string(error.what()) ==
              "mine (step 1) failed in its to_learn() with ValueError: no such thing.");
        CHECK(error.why() == "the step's own code raised it.");
        CHECK(error.fix() == "correct the step's code; sqlearn calls to_apply with SQL "
                             "expressions for a static step and with Python values for a "
                             "dynamic one.");
        CHECK(error.position() == 1);
        const auto *nested = dynamic_cast<const std::nested_exception *>(&error);
        REQUIRE(nested != nullptr);
        CHECK_THROWS_AS(nested->rethrow_nested(), sq::step::Raised);
    }
}

TEST_CASE("unless_refused lets an internal error through", "[compose][diagnose]") {
    CHECK_THROWS_AS(sq::compose::detail::unless_refused([]() -> int {
                        throw sq::core::Error("a bug", "sqlearn's own", "report it");
                    }),
                    sq::core::Error);
    // A step's own refusals are still read as its answer.
    CHECK_FALSE(sq::compose::detail::unless_refused([]() -> int {
                    throw StepError("no", "why", "fix", "s", 1);
                }).has_value());
    CHECK_FALSE(sq::compose::detail::unless_refused([]() -> int {
                    throw sq::step::Raised("to_apply", "TypeError", "no", nullptr);
                }).has_value());
}

TEST_CASE("an error no step can cause starts no diagnosis", "[compose][diagnose]") {
    using duckdb::ExceptionType;
    for (const ExceptionType type :
         {ExceptionType::IO, ExceptionType::PERMISSION, ExceptionType::NETWORK, ExceptionType::HTTP,
          ExceptionType::CONNECTION, ExceptionType::TRANSACTION, ExceptionType::RESOURCE_IN_USE,
          ExceptionType::DATA_CORRUPTION, ExceptionType::FATAL, ExceptionType::INTERRUPT,
          ExceptionType::OUT_OF_MEMORY}) {
        CHECK(!sq::compose::diagnosable(duckdb::ErrorData(type, "no")));
    }
    for (const ExceptionType type : {ExceptionType::CONVERSION, ExceptionType::BINDER,
                                     ExceptionType::CATALOG, ExceptionType::INVALID_INPUT}) {
        CHECK(sq::compose::diagnosable(duckdb::ErrorData(type, "no")));
    }
}

TEST_CASE("a built-in step that fails is sqlearn's bug", "[compose][diagnose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    sq::compose::set_versions({.sqlearn = "9.8.7", .duckdb = "v1.2.3", .python = "3.12.4"});
    const Boom step("word", Boom::Fails::building);
    const sq::core::Error error = internal_error(con, words, step);
    CHECK(std::string(error.what()) ==
          "boom (step 1) is a built-in step (sq.test.boom(cols='word')) and it failed: Catalog "
          "Error: Scalar Function with name no_such_function does not exist!");
    CHECK(error.why() == "this is sqlearn's bug, not a mistake in your pipeline.");
    CHECK(error.fix() == "please report it at https://github.com/glaucis/sqlearn/issues with the "
                         "call, the columns and the versions: sq.test.boom(cols='word'); columns "
                         "word VARCHAR; sqlearn 9.8.7, duckdb v1.2.3, Python 3.12.4.");
}

TEST_CASE("a built-in step's report holds no data", "[compose][diagnose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Boom step("note", Boom::Fails::building);
    const sq::core::Error error =
        internal_error(con, "SELECT * FROM (VALUES ('secret')) t(note)", step);
    const std::string report =
        std::string(error.what()) + " Why: " + error.why() + " Fix: " + error.fix();
    INFO(report);
    CHECK(report.contains("columns note VARCHAR;"));
    CHECK(!report.contains("secret"));
}

TEST_CASE("a built-in step's report names an ENUM column without its values",
          "[compose][diagnose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Boom step("note", Boom::Fails::building);
    const sq::core::Error error =
        internal_error(con, "SELECT 'secret'::ENUM('secret', 'other') AS note", step);
    INFO(error.fix());
    CHECK(error.fix().contains("columns note ENUM;"));
    CHECK(!error.fix().contains("secret"));
}

TEST_CASE("a built-in step failing on the data's values is the user's to fix",
          "[compose][diagnose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Boom step("word", Boom::Fails::on_data);
    const StepError error = refusal(con, words, {&step});
    CHECK(std::string(error.what()) == "boom (step 1) fails while running.");
    CHECK(error.step() == "boom");
    CHECK(error.position() == 1);
    CHECK(error.why().starts_with("DuckDB says: Conversion Error: "));
    CHECK(error.fix() == "check that the data suits the step: give it columns whose values it "
                         "can compute with, of the types it learned from when it applies.");
}

TEST_CASE("the apply's diagnosis names the step whose run first fails", "[compose][diagnose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Applying fine("fine", {"num"}, Applying::Gives::a_double, false);
    const Applying broken("broken", {"word"}, Applying::Gives::a_double, false);
    try {
        diagnose(con, words, {&fine, &broken}, true);
        FAIL("the diagnosis named no step");
    } catch (const StepError &error) {
        CHECK(std::string(error.what()) == "broken (step 2) fails while running.");
        CHECK(error.step() == "broken");
        CHECK(error.position() == 2);
        CHECK(error.why().starts_with("DuckDB says: Conversion Error: "));
    }
    // Bound alone, nothing fails; and a chain whose every step runs is no
    // step's to name: the caller raises its own error.
    CHECK_NOTHROW(diagnose(con, words, {&fine, &broken}, false));
    CHECK_NOTHROW(diagnose(con, numbers, {&fine, &broken}, true));
}

TEST_CASE("a built-in step failing while running on none of the data's values is sqlearn's "
          "bug, its report listing the columns as the steps before made them",
          "[compose][diagnose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // Two values, then a failure: the chain asks it four.
    REQUIRE(!con.Query("CREATE SEQUENCE capped MAXVALUE 2")->HasError());
    const Applying first("first", {"num"}, Applying::Gives::a_double, false);
    const Applying counter("counter", {"num", "word"}, Applying::Gives::sequence, true);
    try {
        diagnose(con, numbers, {&first, &counter}, true);
        FAIL("the diagnosis named no step");
    } catch (const StepError &error) {
        FAIL("a built-in step's failure was the user's: " << error.what());
    } catch (const sq::core::Error &error) {
        CHECK(std::string(error.what())
                  .starts_with("counter (step 2) is a built-in step (sq.test.counter()) and it "
                               "failed: Sequence Error: "));
        INFO(error.fix());
        CHECK(error.fix().contains("; columns num DOUBLE, word VARCHAR;"));
    }
}

TEST_CASE("a built-in step reading no column reports none", "[compose][diagnose]") {
    const Applying none("none", {}, Applying::Gives::same, true);
    bool reported = false;
    try {
        sq::compose::refuse_failed(
            {.step = &none, .position = 1, .name = "none", .columns = {}, .schema = {}},
            duckdb::ErrorData(duckdb::ExceptionType::CATALOG, "gone"), false);
    } catch (const sq::core::Error &error) {
        reported = true;
        CHECK(error.fix().contains("; columns none;"));
    }
    CHECK(reported);
}

TEST_CASE("a built-in step's report names a type with its parameters", "[compose][diagnose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Boom step("amount", Boom::Fails::building);
    const sq::core::Error error = internal_error(con, "SELECT 1.5::DECIMAL(18, 3) AS amount", step);
    INFO(error.fix());
    CHECK(error.fix().contains("columns amount DECIMAL(18,3);"));
}

TEST_CASE("a step's error placed again keeps the error nested in it", "[compose][diagnose]") {
    const Applying step("new", {"num"}, Applying::Gives::same, false);
    const sq::compose::Placed placed{
        .step = &step, .position = 3, .name = "new", .columns = {}, .schema = {}};
    try {
        try {
            throw std::runtime_error("the step's own");
        } catch (const std::exception &) {
            std::throw_with_nested(StepError("no", "why", "fix", "old", 1));
        }
    } catch (const StepError &error) {
        bool placed_again = false;
        try {
            sq::compose::detail::replace_step(error, placed);
        } catch (const StepError &again) {
            placed_again = true;
            CHECK(again.step() == "new");
            CHECK(again.position() == 3);
            const auto *nested = dynamic_cast<const std::nested_exception *>(&again);
            REQUIRE(nested != nullptr);
            CHECK_THROWS_AS(nested->rethrow_nested(), std::runtime_error);
        }
        CHECK(placed_again);
    }
}

TEST_CASE("every DuckDB error of the data's values is the data's", "[compose][diagnose]") {
    using duckdb::ExceptionType;
    for (const ExceptionType type :
         {ExceptionType::CONVERSION, ExceptionType::INVALID_INPUT, ExceptionType::OUT_OF_RANGE,
          ExceptionType::DIVIDE_BY_ZERO, ExceptionType::DECIMAL, ExceptionType::OBJECT_SIZE}) {
        CHECK(sq::compose::of_the_data(duckdb::ErrorData(type, "no")));
    }
    for (const ExceptionType type : {ExceptionType::CATALOG, ExceptionType::BINDER,
                                     ExceptionType::INTERNAL, ExceptionType::MISMATCH_TYPE,
                                     ExceptionType::INVALID_TYPE, ExceptionType::NOT_IMPLEMENTED}) {
        CHECK(!sq::compose::of_the_data(duckdb::ErrorData(type, "no")));
    }
}

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): the positions are the
// chains' own.

TEST_CASE("the reruns build the run as it ran, each step applied where the run applied it",
          "[compose][diagnose]") {
    // broken's cast fails only on wordy's output ('n1', 'n2'): its rerun
    // fails only with wordy applied before it, as the run applied it.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Shaped wordy("wordy", "num", Shaped::Learns::largest, Shaped::Applies::text);
    const Casting broken("broken", "num");
    const StepError failed = refusal(con, numbers, {&wordy, &broken});
    CHECK(std::string(failed.what()) == "broken (step 2) fails while running.");
    CHECK(failed.position() == 2);
}

TEST_CASE("a step adding nothing to the run is rerun with no statement of its own",
          "[compose][diagnose]") {
    // Before any step learns, or a step with no learn stage: neither has a
    // learn stage to read, so neither is named.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Casting broken("broken", "word");
    for (const Shaped::Learns learns : {Shaped::Learns::none_at_all, Shaped::Learns::nothing}) {
        const Shaped first("first", "num", learns, Shaped::Applies::column);
        const StepError failed = refusal(con, words, {&first, &broken});
        CHECK(failed.step() == "broken");
        CHECK(failed.position() == 2);
    }
}

TEST_CASE("a step whose data stage fails is named, not the step reading it",
          "[compose][diagnose]") {
    // caster's output, word as a number, fails while running; reader's
    // largest value reads it whole.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Shaped caster("caster", "word", Shaped::Learns::largest, Shaped::Applies::number);
    const Shaped reader("reader", "word", Shaped::Learns::largest, Shaped::Applies::column);
    const StepError failed = refusal(con, words, {&caster, &reader});
    CHECK(std::string(failed.what()) == "caster (step 1) fails while running.");
    CHECK(failed.position() == 1);
}

TEST_CASE("the step that fails is found past the 42nd", "[compose][diagnose]") {
    // No count bounds a chain (ADR 0098): 43 steps learning nothing, then the
    // one that fails.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    std::vector<std::unique_ptr<Shaped>> made;
    std::vector<const sq::step::Step *> steps;
    for (int at = 0; at < 43; ++at) {
        made.push_back(std::make_unique<Shaped>("idle", "num", Shaped::Learns::none_at_all,
                                                Shaped::Applies::column));
        steps.push_back(made.back().get());
    }
    const Casting broken("broken", "word");
    steps.push_back(&broken);
    const StepError failed = refusal(con, words, steps);
    CHECK(failed.step() == "broken");
    CHECK(failed.position() == 44);
}

/// Return the data's refusal of a chain learned, or applied, over an input:
/// a `core::UserError` that names no step.
/// @return Its message; fails the test for a step's refusal or none.
std::string data_refusal(const std::function<void()> &run) {
    try {
        run();
    } catch (const StepError &error) {
        FAIL("a step was named: " << error.message());
    } catch (const sq::core::UserError &error) {
        return error.message();
    }
    FAIL("nothing was refused");
    return "";
}

/// The data's refusal's text, its Why's DuckDB line cut to its kind.
constexpr std::string_view unreadable =
    "the data fails while it is read, before any step. Why: DuckDB says: Conversion Error: ";

/// Its Fix.
constexpr std::string_view unreadable_fix =
    " Fix: check the data and where it comes from: a value it holds, or the query, view or "
    "file that makes it, fails as DuckDB reads it whole.";

TEST_CASE("an input that fails while it is read is the data's, naming no step",
          "[compose][diagnose]") {
    // The view's own x, a CAST of a text that is no number, fails once read:
    // the input is read alone first, so neither keeper, before the failing
    // read, nor broken, the first step to read x, is named.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query("CREATE VIEW bad AS SELECT num, CAST(word AS DOUBLE)::VARCHAR AS x "
                            "FROM (" +
                            std::string(words) + ")")
                      ->HasError());
    const Input input = sq::compose::input(con, "SELECT * FROM bad");
    const Keeper keeper("num");
    const Casting broken("broken", "x");
    SECTION("at learn") {
        const std::vector<const sq::step::Step *> steps{&keeper, &broken};
        Inspections memory;
        const std::string message =
            data_refusal([&] { (void)sq::compose::learn_chain(con, input, steps, memory); });
        CHECK(message.starts_with(unreadable));
        CHECK(message.ends_with(unreadable_fix));
    }
    SECTION("at apply, its rows read whole") {
        const Shaped idle("idle", "x", Shaped::Learns::none_at_all, Shaped::Applies::column);
        const std::vector<const sq::step::Step *> steps{&idle};
        const std::vector<sq::step::Values> values(steps.size());
        Inspections memory;
        const std::string message = data_refusal(
            [&] { sq::compose::diagnose_apply(con, input, steps, values, &memory, {}, true); });
        CHECK(message.starts_with(unreadable));
        CHECK(message.ends_with(unreadable_fix));
    }
}

TEST_CASE("a failure the reruns do not meet again reaches the caller as DuckDB gave it",
          "[compose][diagnose]") {
    // flaky fails on its first call alone, as a nondeterministic user's SQL
    // may: the run fails, the reruns do not, so no step is named and the
    // run's own refusal is raised unchanged. A step learning nothing after
    // the last that learns adds no rerun of its own.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // How many times flaky has run: it fails on its first call alone.
    const auto flaky_calls = std::make_shared<std::atomic<int>>(0);
    duckdb::ScalarFunction flaky(
        "flaky", {duckdb::LogicalType::VARCHAR}, duckdb::LogicalType::VARCHAR,
        [flaky_calls](duckdb::DataChunk &args, duckdb::ExpressionState &state,
                      duckdb::Vector &result) {
            (void)state;
            if ((*flaky_calls)++ == 0) {
                throw duckdb::ConversionException("flaky fails once");
            }
            result.Reference(args.data.at(0));
        });
    flaky.SetStability(duckdb::FunctionStability::VOLATILE);
    flaky.SetFallible();
    duckdb::CreateScalarFunctionInfo info(flaky);
    con.context->RegisterFunction(info);
    const Input input = sq::compose::input(con, numbers);
    const Flaky step;
    const Shaped idle("idle", "num", Shaped::Learns::none_at_all, Shaped::Applies::column);
    const std::vector<const sq::step::Step *> steps{&step, &idle};
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("the chain learned");
    } catch (const sq::compose::Refused &refused) {
        CHECK(std::string(refused.what()) == "DuckDB refused the query that learns the steps.");
        CHECK(refused.error().Type() == duckdb::ExceptionType::CONVERSION);
        CHECK(refused.why().starts_with("Conversion Error: flaky fails once"));
    }
    CHECK(*flaky_calls > 1);
}

TEST_CASE("a stop asked for while the run fails stops the diagnosis before its first rerun",
          "[compose][diagnose]") {
    // stopping asks for a stop and fails, as a Ctrl-C landing as the run
    // fails: the diagnosis's reruns ask before they run, as a run does, so
    // the stop is never lost.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    duckdb::ScalarFunction stopping(
        "stopping", {duckdb::LogicalType::VARCHAR}, duckdb::LogicalType::VARCHAR,
        [](duckdb::DataChunk &args, duckdb::ExpressionState &state, duckdb::Vector &result) {
            (void)args;
            (void)state;
            (void)result;
            sq::compose::request_interrupt();
            throw duckdb::ConversionException("stopping fails");
        });
    stopping.SetStability(duckdb::FunctionStability::VOLATILE);
    stopping.SetFallible();
    duckdb::CreateScalarFunctionInfo info(stopping);
    con.context->RegisterFunction(info);
    const Input input = sq::compose::input(con, numbers);
    const Flaky step("stopping");
    const std::vector<const sq::step::Step *> steps{&step};
    Inspections memory;
    sq::compose::watch_runs(true);
    CHECK_THROWS_AS(sq::compose::learn_chain(con, input, steps, memory),
                    duckdb::InterruptException);
    sq::compose::watch_runs(false);
}

TEST_CASE("a broken column no step reads never hides the step's own error", "[compose][diagnose]") {
    // The view's broken column fails once read, but no step reads it: the
    // input is read for the columns the steps read alone, so broken, whose
    // own cast fails on word, is named.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query("CREATE VIEW half AS SELECT num, word, "
                            "CAST(word AS DOUBLE)::VARCHAR AS unread FROM (" +
                            std::string(words) + ")")
                      ->HasError());
    const Casting broken("broken", "word");
    const StepError failed = refusal(con, "SELECT * FROM half", {&broken});
    CHECK(std::string(failed.what()) == "broken (step 1) fails while running.");
    CHECK(failed.position() == 1);
}

TEST_CASE("the input is read whole when a step's columns cannot be asked over it",
          "[compose][diagnose]") {
    // unasked raises over the input (num reaches it there), so which input
    // columns the chain reads is not known: every one is read, then broken,
    // whose cast fails on word, is named. The planner never asks it over
    // num, which shaped's output, of a type it does not know, leaves out.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Casting broken("broken", "word");
    const Shaped shaped("shaped", "num", Shaped::Learns::none_at_all, Shaped::Applies::text);
    const Unasked unasked;
    const StepError failed = refusal(con, words, {&broken, &shaped, &unasked});
    CHECK(std::string(failed.what()) == "broken (step 1) fails while running.");
    CHECK(failed.position() == 1);
}

namespace {

/// Parse one select.
/// @param sql Its text.
/// @return It.
duckdb::unique_ptr<duckdb::SelectStatement> parsed(const std::string &sql) {
    duckdb::Parser parser(duckdb::ParserOptions::Builtin());
    parser.ParseQuery(sql);
    return duckdb::unique_ptr_cast<duckdb::SQLStatement, duckdb::SelectStatement>(
        std::move(parser.statements.at(0)));
}

/// Return DuckDB's refusal of a statement bound on a connection.
/// @param con The connection.
/// @param statement The statement, which DuckDB must refuse.
/// @return The refusal.
duckdb::ErrorData refusal(duckdb::Connection &con, const duckdb::SelectStatement &statement) {
    try {
        (void)con.context->BindStatement(statement.Copy());
    } catch (const std::exception &refused) {
        return duckdb::ErrorData(refused);
    }
    FAIL("DuckDB bound the statement");
    return {};
}

/// Return whether the connection holds max_expression_depth of its own,
/// and its value as the connection reads it.
std::pair<bool, std::uint64_t> depth_setting(duckdb::Connection &con) {
    duckdb::Value set;
    (void)con.context->TryGetCurrentSetting(duckdb::Identifier("max_expression_depth"), set);
    return {
        con.context->config.user_settings.IsSet(duckdb::MaxExpressionDepthSetting::SettingIndex),
        set.GetValue<std::uint64_t>()};
}

/// Check the net for a lowered max_expression_depth on a connection where
/// `set` lowered it to 20: 1 + 1 + ... nested 30 deep, which DuckDB's
/// binder refuses at 20 and binds at its default, is the setting's; a
/// statement reading a column nobody has fails at both, the step's own
/// refusal, or a built-in step's sqlearn's bug. The setting is put back as
/// it was after each.
void check_lowered_depth(const char *set) {
    std::string deep = "1";
    for (int at = 0; at < 30; ++at) {
        deep.insert(0, "(");
        deep += " + 1)";
    }
    const auto too_deep = parsed("SELECT " + deep + " AS x");
    const auto missing = parsed("SELECT nope FROM (SELECT 1 AS x)");
    const Applying users("users", {"x"}, Applying::Gives::same, false);
    const Applying built("built", {"x"}, Applying::Gives::same, true);
    const auto placed = [](const Applying &step) {
        return sq::compose::Placed{
            .step = &step, .position = 2, .name = step.name(), .columns = {"x"}, .schema = {}};
    };
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query(set)->HasError());
    const auto before = depth_setting(con);
    REQUIRE(before.second == 20);

    const duckdb::ErrorData deep_refused = refusal(con, *too_deep);
    REQUIRE(deep_refused.Type() == duckdb::ExceptionType::BINDER);
    for (const Applying *step : {&users, &built}) {
        try {
            sq::compose::refuse_failed(placed(*step), deep_refused, false, con.context.get(),
                                       too_deep.get());
        } catch (const sq::core::UserError &error) {
            CHECK(error.message().starts_with(
                "DuckDB refused the statement the steps build while binding or planning it. "
                "Why: max_expression_depth is 20, lowered from DuckDB's default 1000, and the "
                "chain needs more levels: it binds at the default. DuckDB says: Binder Error: "
                "Max expression depth limit of 20 exceeded."));
        } catch (const std::exception &error) {
            FAIL("not the setting's: " << error.what());
        }
        CHECK(depth_setting(con) == before);
    }

    const duckdb::ErrorData missing_refused = refusal(con, *missing);
    try {
        sq::compose::refuse_failed(placed(users), missing_refused, false, con.context.get(),
                                   missing.get());
    } catch (const StepError &error) {
        CHECK(std::string(error.what()) ==
              "users (step 2) reads column 'nope', which is not in the data reaching it.");
    }
    CHECK(depth_setting(con) == before);
    try {
        sq::compose::refuse_failed(placed(built), missing_refused, false, con.context.get(),
                                   missing.get());
    } catch (const sq::core::UserError &error) {
        FAIL("a built-in step's own bug was the user's: " << error.message());
    } catch (const sq::core::Error &error) {
        CHECK(std::string(error.what()).starts_with("built (step 2) is a built-in step"));
    }
    CHECK(depth_setting(con) == before);
}

} // namespace

TEST_CASE("a refusal at a lowered max_expression_depth is the setting's only when the statement "
          "binds at DuckDB's default",
          "[compose][diagnose][depth]") {
    // Lowered on the connection, and for every connection (none of its own).
    check_lowered_depth("SET max_expression_depth = 20");
    check_lowered_depth("SET GLOBAL max_expression_depth = 20");
}

namespace {

/// The bind of `fussy(x)`: refused by DuckDB's binder under DuckDB's
/// default max_expression_depth, and at the default the failure of DuckDB's
/// own kind the test asks for (`fussy_fails`).
duckdb::unique_ptr<duckdb::FunctionData> fussy_bind(duckdb::BindScalarFunctionInput &input);

/// @return What `fussy` raises at DuckDB's default, for the test to set.
std::atomic<duckdb::ExceptionType> &fussy_fails() {
    static std::atomic<duckdb::ExceptionType> kind{duckdb::ExceptionType::OUT_OF_MEMORY};
    return kind;
}

duckdb::unique_ptr<duckdb::FunctionData> fussy_bind(duckdb::BindScalarFunctionInput &input) {
    const auto limit =
        duckdb::Settings::Get<duckdb::MaxExpressionDepthSetting>(input.GetClientContext());
    if (limit < std::stoull(duckdb::MaxExpressionDepthSetting::DefaultValue)) {
        throw duckdb::BinderException("fussy refuses a lowered limit");
    }
    if (fussy_fails().load() == duckdb::ExceptionType::INTERNAL) {
        throw duckdb::InternalException("fussy breaks");
    }
    throw duckdb::OutOfMemoryException("fussy runs out");
}

} // namespace

TEST_CASE("DuckDB's own failure binding again at its default is no step's",
          "[compose][diagnose][depth]") {
    // fussy is refused by DuckDB's binder at 20, and at the default fails
    // for a reason of DuckDB's own (out of memory, its internal error): that
    // failure is raised as DuckDB gave it, never a user's step's.
    for (const auto kind :
         {duckdb::ExceptionType::OUT_OF_MEMORY, duckdb::ExceptionType::INTERNAL}) {
        INFO(duckdb::Exception::ExceptionTypeToString(kind));
        fussy_fails() = kind;
        duckdb::DuckDB db(nullptr);
        duckdb::Connection con(db);
        duckdb::ScalarFunction fussy(
            "fussy", {duckdb::LogicalType::BIGINT}, duckdb::LogicalType::BIGINT,
            [](duckdb::DataChunk &args, duckdb::ExpressionState &state, duckdb::Vector &result) {
                (void)state;
                result.Reference(args.data.at(0));
            });
        fussy.SetBindCallback(fussy_bind);
        duckdb::CreateScalarFunctionInfo info(fussy);
        con.context->RegisterFunction(info);
        REQUIRE_FALSE(con.Query("SET max_expression_depth = 20")->HasError());
        const auto statement = parsed("SELECT fussy(1) AS x");
        const duckdb::ErrorData refused = refusal(con, *statement);
        REQUIRE(refused.Type() == duckdb::ExceptionType::BINDER);
        const Applying users("users", {"x"}, Applying::Gives::same, false);
        try {
            sq::compose::refuse_failed(
                {.step = &users, .position = 1, .name = "users", .columns = {"x"}, .schema = {}},
                refused, false, con.context.get(), statement.get());
        } catch (const sq::core::UserError &error) {
            FAIL("blamed: " << error.what());
        } catch (const sq::core::Error &error) {
            FAIL("blamed: " << error.what());
        } catch (const std::exception &raised) {
            CHECK(duckdb::ErrorData(raised).Type() == kind);
        }
    }
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
