/// @file
/// A chain learned in runs (spec §4.4, ADR 0074): one statement a run, run
/// *r* reading the input with the steps of earlier runs applied with their
/// real values, a dynamic step's `to_apply` called only with them, and each
/// read of the data inside a run reported as a pass with its reason (ADR
/// 0078).
#include "compose/compose.hpp"
#include "compose/plan.hpp"

#include "agg/agg.hpp"
#include "core/error.hpp"
#include "expr/aggregates.hpp"
#include "expr/tree.hpp"
#include "memory/memory.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp" // IWYU pragma: keep
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/sql_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <functional>
// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <format>
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map> // IWYU pragma: keep
#include <utility>
#include <vector>

namespace {

using sq::compose::Input;
using sq::compose::Inspections;
using sq::compose::Learning;
using sq::compose::Pass;
using sq::step::Applied;
using sq::step::Field;
using sq::step::Kind;
using sq::step::Learned;
using sq::step::Learns;
using sq::step::Output;
using sq::step::Schema;
using sq::step::Values;

/// What a stub learns for a column: each name and how to build its value
/// from the column.
using Builders = std::vector<std::pair<std::string, std::function<sq::expr::Tree(const Field &)>>>;

/// A call of one argument.
sq::expr::Tree unary(std::string_view function, sq::expr::Tree x) {
    std::vector<sq::expr::Tree> args;
    args.push_back(std::move(x));
    return sq::expr::call(function, std::move(args));
}

/// A call of two arguments.
sq::expr::Tree binary(std::string_view function, sq::expr::Tree left, sq::expr::Tree right) {
    std::vector<sq::expr::Tree> args;
    args.push_back(std::move(left));
    args.push_back(std::move(right));
    return sq::expr::call(function, std::move(args));
}

/// `sq.agg.<name>(x)`, as G1 builds it.
sq::expr::Tree agg_of(std::string_view name, sq::expr::Tree x) {
    const sq::agg::Aggregate *found = sq::agg::lookup(name);
    REQUIRE(found != nullptr);
    return sq::expr::build(*found, std::move(x));
}

/// `sq.agg.mean(x)`.
sq::expr::Tree mean_of(const Field &x) {
    return agg_of("mean", sq::expr::column(x.name));
}

/// `sq.agg.std(x)`.
sq::expr::Tree std_of(const Field &x) {
    return agg_of("std", sq::expr::column(x.name));
}

/// `sq.agg.median(x)`.
sq::expr::Tree median_of(const Field &x) {
    return agg_of("median", sq::expr::column(x.name));
}

/// `sq.agg.mean(x - sq.agg.median(x))`: a median nested in a mean.
sq::expr::Tree centred_mean_of(const Field &x) {
    return agg_of("mean", binary("-", sq::expr::column(x.name), median_of(x)));
}

/// A static step reading the columns its selector chooses (every column
/// when it has none), learning what it is given, and applying `x - <first
/// learned>` (the column itself when it learns nothing).
class Learner final : public sq::step::Step {
public:
    Learner(std::string name, Builders builders, std::optional<sq::select::Selector> cols = {})
        : name_(std::move(name)), builders_(std::move(builders)), cols_(std::move(cols)) {}

    Learner(std::string name, Builders builders, std::vector<std::string> names)
        : Learner(std::move(name), std::move(builders),
                  sq::select::Selector::cols(std::move(names))) {}

    [[nodiscard]] std::string name() const override { return name_; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        if (cols_) {
            return cols_->resolve(sq::step::selectable(schema));
        }
        std::vector<std::string> all;
        all.reserve(schema.size());
        for (const Field &field : schema) {
            all.push_back(field.name);
        }
        return all;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        for (const auto &[name, build] : builders_) {
            learns.push_back({.name = name, .aggregate = build(x)});
        }
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        if (builders_.empty()) {
            return sq::expr::column(x.name);
        }
        return binary("-", sq::expr::column(x.name), learned[builders_.front().first].Copy());
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override { return cols_; }

private:
    std::string name_;
    Builders builders_;
    std::optional<sq::select::Selector> cols_;
};

/// An undeclared step that centres every column it reads (the ones named,
/// every column when none is) on its mean, and needs the mean of `b`
/// itself, given as a value, not a reference to it: inspected on the first
/// column it reads, `a`, it is static; on `b` it is not.
class Odd final : public sq::step::Step {
public:
    Odd() = default;

    explicit Odd(std::vector<std::string> names)
        : cols_(sq::select::Selector::cols(std::move(names))) {}

    [[nodiscard]] std::string name() const override { return "odd"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        if (cols_) {
            return cols_->resolve(sq::step::selectable(schema));
        }
        std::vector<std::string> all;
        all.reserve(schema.size());
        for (const Field &field : schema) {
            all.push_back(field.name);
        }
        return all;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "mean", .aggregate = mean_of(x)});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        if (x.name == "b") {
            // Its value, given as a value, as Python's float(learned.mean).
            const duckdb::Value *mean = learned.value("mean");
            if (mean == nullptr || !learned.as_values()) {
                throw sq::core::StepError("odd needs b's mean.", "it writes it in.",
                                          "learn it first.", "odd", 0);
            }
            return binary("-", sq::expr::column(x.name), sq::expr::constant(*mean));
        }
        return binary("-", sq::expr::column(x.name), learned["mean"].Copy());
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override { return cols_; }

private:
    std::optional<sq::select::Selector> cols_;
};

/// A dynamic step: it learns a text column's sorted distinct values and
/// creates a column `<x>_<value>` of 1 or 0 for each, the column itself gone
/// (a one-hot encoding). It records whether each `to_apply` was given its
/// real values.
class Categories final : public sq::step::Step {
public:
    explicit Categories(std::string column,
                        duckdb::LogicalType creates = duckdb::LogicalType::DOUBLE)
        : column_(std::move(column)), creates_(std::move(creates)) {}

    [[nodiscard]] std::string name() const override { return "categories"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {column_};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "values",
                          .aggregate = unary("list_sort", unary("list_distinct", agg_of_list(x)))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        const duckdb::Value *values = learned.value("values");
        given_.push_back(values != nullptr);
        if (values == nullptr) {
            throw sq::core::StepError("categories needs its values.", "it creates a column each.",
                                      "learn it first.", "categories", 0);
        }
        std::vector<Output> outputs;
        for (const duckdb::Value &one : duckdb::ListValue::GetChildren(*values)) {
            outputs.push_back(
                {.label = one.ToString(),
                 .expression = duckdb::make_uniq<duckdb::CastExpression>(
                     duckdb::LogicalType::DOUBLE,
                     binary("=", sq::expr::column(x.name), sq::expr::constant(one)))});
        }
        return outputs;
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::dynamic; }

    [[nodiscard]] std::optional<duckdb::LogicalType> creates() const override { return creates_; }

    /// Return, for each `to_apply` call, whether it was given real values.
    [[nodiscard]] const std::vector<bool> &given() const { return given_; }

private:
    /// `list(x)`, every value of the column.
    static sq::expr::Tree agg_of_list(const Field &x) {
        return unary("list", sq::expr::column(x.name));
    }

    std::string column_;
    duckdb::LogicalType creates_;
    mutable std::vector<bool> given_;
};

/// What branchy multiplies a column by on its branch.
constexpr double twice = 2.0;

/// A user's step (not built in) reading the columns named, learning each
/// one's mean, `mean`, and applying `x - mean`; when the mean it is given as
/// a value equals `branch`, it applies `x * 2` instead (as text when asked),
/// or raises, a branch the inspection's stand-ins never reach. Each
/// `to_apply` call is recorded: its column, and its mean as a value or
/// nothing for a reference.
class Branchy final : public sq::step::Step {
public:
    /// What the step does on the branch.
    enum class On : std::uint8_t { doubles, text, raises };

    Branchy(std::vector<std::string> names, std::optional<Kind> declared, double branch = 2.5,
            On on = On::doubles, std::optional<std::string> needs = std::nullopt,
            bool selects = false)
        : names_(std::move(names)), declared_(declared), branch_(branch), on_(on),
          needs_(std::move(needs)), selects_(selects) {}

    [[nodiscard]] std::string name() const override { return "branchy"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return names_;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "mean", .aggregate = mean_of(x)});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        const duckdb::Value *mean = learned.value("mean");
        calls_.emplace_back(x.name, mean != nullptr ? std::optional(*mean) : std::nullopt);
        if (mean == nullptr && needs_ == x.name) {
            throw sq::core::StepError("branchy needs this mean.", "it writes it in.",
                                      "learn it first.", "branchy", 0);
        }
        if (mean != nullptr && !mean->IsNull() && mean->type().IsNumeric() &&
            mean->GetValue<double>() == branch_) {
            if (on_ == On::raises) {
                throw sq::core::StepError("branchy refuses its mean.", "it is the branch.",
                                          "learn another.", "branchy", 0);
            }
            auto doubled = binary("*", sq::expr::column(x.name),
                                  sq::expr::constant(duckdb::Value::DOUBLE(twice)));
            if (on_ == On::text) {
                return duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::VARCHAR,
                                                                 std::move(doubled));
            }
            return doubled;
        }
        return binary("-", sq::expr::column(x.name), learned["mean"].Copy());
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return declared_; }

    [[nodiscard]] bool keeps_inputs() const override { return declared_ == Kind::dynamic; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        if (!selects_) {
            return std::nullopt;
        }
        return sq::select::Selector::cols(names_);
    }

    [[nodiscard]] bool built_in() const override { return false; }

    /// Return each `to_apply` call: its column, and its mean as a value.
    [[nodiscard]] const std::vector<std::pair<std::string, std::optional<duckdb::Value>>> &
    calls() const {
        return calls_;
    }

private:
    std::vector<std::string> names_;
    std::optional<Kind> declared_;
    double branch_;
    On on_;
    std::optional<std::string> needs_;
    bool selects_;
    mutable std::vector<std::pair<std::string, std::optional<duckdb::Value>>> calls_;
};

/// A user's step learning nothing over the columns named (x when none is
/// given, every column for an empty list)
/// that applies `length(x)` to a text column and `x + 1` to any other: its
/// answer depends on the column's type; asked to, it raises on a DECIMAL,
/// and then declares nothing, so the planner's guess of it is never raised,
/// and has an identity, so its inspection is remembered.
class Typed final : public sq::step::Step {
public:
    explicit Typed(std::vector<std::string> names = {"x"}, bool refuses_decimals = false)
        : names_(std::move(names)), refuses_decimals_(refuses_decimals) {}

    [[nodiscard]] std::string name() const override { return "typed"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        if (!names_.empty()) {
            return names_;
        }
        std::vector<std::string> all;
        all.reserve(schema.size());
        for (const Field &field : schema) {
            all.push_back(field.name);
        }
        return all;
    }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        if (names_.empty()) {
            return std::nullopt;
        }
        return sq::select::Selector::cols(names_);
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        (void)x;
        return {};
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        if (refuses_decimals_ && x.type.id() == duckdb::LogicalTypeId::DECIMAL) {
            throw sq::core::StepError("typed refuses a decimal.", "it adds a double.",
                                      "cast it first.", "typed", 0);
        }
        if (x.type.id() == duckdb::LogicalTypeId::VARCHAR) {
            return unary("length", sq::expr::column(x.name));
        }
        return binary("+", sq::expr::column(x.name),
                      sq::expr::constant(duckdb::Value::DOUBLE(1.0)));
    }

    [[nodiscard]] bool learns() const override { return false; }

    [[nodiscard]] std::optional<Kind> declared() const override {
        return refuses_decimals_ ? std::nullopt : std::optional(Kind::stable);
    }

    [[nodiscard]] std::optional<std::string> identity() const override {
        return refuses_decimals_ ? std::optional<std::string>("typed") : std::nullopt;
    }

    [[nodiscard]] bool built_in() const override { return false; }

private:
    std::vector<std::string> names_;
    bool refuses_decimals_;
};

/// A step reading the columns named (every column when none is), learning
/// each one's least and largest value, `low` then `high`, and applying
/// `x - high`, its second value; a user's step when asked, else built in.
/// On the column `idle` it learns nothing and applies the column itself;
/// `low` is kept to itself when `hidden`, and a call recording it then says
/// so when it is given.
class Range final : public sq::step::Step {
public:
    explicit Range(std::vector<std::string> names = {}, bool user = false,
                   std::optional<Kind> declared = Kind::stable, std::string idle = "",
                   bool hidden = false)
        : names_(std::move(names)), user_(user), declared_(declared), idle_(std::move(idle)),
          hidden_(hidden) {}

    [[nodiscard]] std::string name() const override { return "range"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        if (!names_.empty()) {
            return names_;
        }
        std::vector<std::string> all;
        all.reserve(schema.size());
        for (const Field &field : schema) {
            all.push_back(field.name);
        }
        return all;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        if (x.name == idle_) {
            return learns;
        }
        learns.push_back({.name = "low",
                          .aggregate = unary("min", sq::expr::column(x.name)),
                          .hidden = hidden_});
        learns.push_back({.name = "high", .aggregate = unary("max", sq::expr::column(x.name))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        const duckdb::Value *high = learned.value("high");
        columns_.push_back(
            x.name + " " + (high != nullptr ? high->ToString() : "ref") +
            (hidden_ && std::ranges::contains(learned.names(), "low") ? " low" : ""));
        if (x.name == idle_) {
            return sq::expr::column(x.name);
        }
        return binary("-", sq::expr::column(x.name), learned["high"].Copy());
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return declared_; }

    [[nodiscard]] std::optional<std::string> identity() const override {
        return user_ ? std::optional<std::string>("range") : std::nullopt;
    }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        if (names_.empty()) {
            return std::nullopt;
        }
        return sq::select::Selector::cols(names_);
    }

    [[nodiscard]] bool built_in() const override { return !user_; }

    /// Return each `to_apply` call's column and its high, `ref` for a
    /// reference, and forget them.
    [[nodiscard]] std::vector<std::string> taken() const { return std::exchange(columns_, {}); }

private:
    std::vector<std::string> names_;
    bool user_;
    std::optional<Kind> declared_;
    std::string idle_;
    bool hidden_;
    mutable std::vector<std::string> columns_;
};

/// A dynamic step that reads x once the encoder of city has applied (a
/// column `city_...` reaches it), and before that nothing, or, when
/// `raises`, raises if x reaches it; it learns x's mean and creates `x_p`,
/// x less it, taking x away; when it does not `learn`, an undeclared step,
/// it creates `x_p` as x itself.
class Picky final : public sq::step::Step {
public:
    explicit Picky(bool raises = false, bool learns = true) : raises_(raises), learns_(learns) {}

    [[nodiscard]] std::string name() const override { return "picky"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        if (std::ranges::any_of(
                schema, [](const Field &field) { return field.name.starts_with("city_"); })) {
            return {"x"};
        }
        if (raises_ && std::ranges::contains(schema, std::string("x"), &Field::name)) {
            throw sq::core::StepError("picky reads x after the encoder.", "it needs city_.",
                                      "encode first.", "picky", 0);
        }
        return {};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        if (learns_) {
            learns.push_back({.name = "mean", .aggregate = mean_of(x)});
        }
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        std::vector<Output> outputs;
        outputs.push_back(
            {.label = "p",
             .expression = learns_ ? binary("-", sq::expr::column(x.name), learned["mean"].Copy())
                                   : sq::expr::column(x.name)});
        return outputs;
    }

    [[nodiscard]] bool learns() const override { return learns_; }

    [[nodiscard]] std::optional<Kind> declared() const override {
        return learns_ ? std::optional(Kind::dynamic) : std::nullopt;
    }

    [[nodiscard]] std::optional<duckdb::LogicalType> creates() const override {
        return duckdb::LogicalType::DOUBLE;
    }

private:
    bool raises_;
    bool learns_;
};

/// A static step reading the text columns, learning each one's least value,
/// `low`, and applying the column itself; with `keep`, beside the column as
/// `<column>_low`.
class Lowest final : public sq::step::Step {
public:
    explicit Lowest(std::string name, bool keep = false) : name_(std::move(name)), keep_(keep) {}

    [[nodiscard]] std::string name() const override { return name_; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        return sq::select::Selector::string().resolve(sq::step::selectable(schema));
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "low", .aggregate = unary("min", sq::expr::column(x.name))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        return sq::select::Selector::string();
    }

    [[nodiscard]] bool keep() const override { return keep_; }

    [[nodiscard]] std::optional<std::string> suffix() const override {
        return keep_ ? std::optional<std::string>("low") : std::nullopt;
    }

private:
    std::string name_;
    bool keep_;
};

/// A static step reading x, learning its mean and applying `x - mean`,
/// that asks for a stop (`request_interrupt`) when given its mean as a
/// value, as applied in a run after the one it learned in.
class Stopper final : public sq::step::Step {
public:
    [[nodiscard]] std::string name() const override { return "stopper"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {"x"};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "mean", .aggregate = mean_of(x)});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        if (learned.value("mean") != nullptr) {
            sq::compose::request_interrupt();
        }
        return binary("-", sq::expr::column(x.name), learned["mean"].Copy());
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        return sq::select::Selector::cols({"x"});
    }
};

/// A dynamic step with a selector of one text column: it learns the
/// column's largest value and creates `<x>_s`, the column as it is, taking
/// the column away.
class Relabel final : public sq::step::Step {
public:
    explicit Relabel(std::string column) : column_(std::move(column)) {}

    [[nodiscard]] std::string name() const override { return "relabel"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {column_};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "high", .aggregate = unary("max", sq::expr::column(x.name))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        std::vector<Output> outputs;
        outputs.push_back({.label = "s", .expression = sq::expr::column(x.name)});
        return outputs;
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::dynamic; }

    [[nodiscard]] std::optional<duckdb::LogicalType> creates() const override {
        return duckdb::LogicalType::VARCHAR;
    }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        return sq::select::Selector::cols({column_});
    }

private:
    std::string column_;
};

/// What a `Rewrite` step declares, true or not.
struct Says {
    std::optional<duckdb::LogicalType> creates;
    bool keeps_inputs = false;
    /// Whether `keeps_inputs` is stated (else left unset, the planner's
    /// guess).
    bool states_keeps_inputs = true;
    bool keep = false;
    bool copies_inputs = false;
    /// The output's label: "" writes the column back, or with `keep`
    /// names it `<x>_copy`.
    std::string label;
    /// The type it says it writes a column back or copies it as; the
    /// column's own when nothing.
    std::optional<duckdb::LogicalType> kept;
    /// A column it makes a second output of, labelled `more`.
    std::string more_on;
    /// A column it makes no output of.
    std::string none_on;
};

/// A dynamic step reading the columns named: it learns each one's largest
/// value and returns the column cast to a type, under the column's own name
/// (the label ""), or with `keep` beside it as `<x>_copy`, or under a label;
/// on one column a second output, on one none. What it declares is given, so
/// it may lie.
class Rewrite final : public sq::step::Step {
public:
    Rewrite(std::vector<std::string> columns, duckdb::LogicalType makes, Says says)
        : columns_(std::move(columns)), makes_(std::move(makes)), says_(std::move(says)) {}

    Rewrite(std::string column, duckdb::LogicalType makes, Says says)
        : Rewrite(std::vector<std::string>{std::move(column)}, std::move(makes), std::move(says)) {}

    [[nodiscard]] std::string name() const override { return "rewrite"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return columns_;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "high", .aggregate = agg_of("max", sq::expr::column(x.name))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        std::vector<Output> outputs;
        if (x.name == says_.none_on) {
            return outputs;
        }
        outputs.push_back({.label = says_.keep && says_.label.empty() ? "copy" : says_.label,
                           .expression = duckdb::make_uniq<duckdb::CastExpression>(
                               makes_, sq::expr::column(x.name))});
        if (x.name == says_.more_on) {
            outputs.push_back({.label = "more",
                               .expression = duckdb::make_uniq<duckdb::CastExpression>(
                                   makes_, sq::expr::column(x.name))});
        }
        return outputs;
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::dynamic; }

    [[nodiscard]] std::optional<duckdb::LogicalType> creates() const override {
        return says_.creates;
    }

    [[nodiscard]] bool keeps_inputs() const override { return says_.keeps_inputs; }

    [[nodiscard]] bool declares_keeps_inputs() const override { return says_.states_keeps_inputs; }

    [[nodiscard]] bool keep() const override { return says_.keep; }

    [[nodiscard]] bool copies_inputs() const override { return says_.copies_inputs; }

    [[nodiscard]] duckdb::LogicalType kept_type(const Field &x) const override {
        return says_.kept.value_or(x.type);
    }

    [[nodiscard]] bool built_in() const override { return false; }

private:
    std::vector<std::string> columns_;
    duckdb::LogicalType makes_;
    Says says_;
};

/// Learn a chain whose first step lies about what it makes, and return the
/// refusal: a StepError naming that step at position 1.
/// @param con The connection.
/// @param sql The input.
/// @param steps The chain.
/// @return The refusal's what, Why and Fix, one line each.
std::string refused(duckdb::Connection &con, std::string_view sql,
                    std::span<const sq::step::Step *const> steps) {
    const Input input = sq::compose::input(con, sql);
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
    } catch (const sq::core::StepError &error) {
        CHECK(error.position() == 1);
        return std::string(error.what()) + "\n" + error.why() + "\n" + error.fix();
    }
    FAIL("the chain learned");
    return "";
}

/// Return the value a step learned for a column under a name.
duckdb::Value learned_value(const Values &values, std::string_view column, std::string_view name) {
    for (const auto &column_values : values) {
        if (column_values.column != column) {
            continue;
        }
        for (const auto &[learned, value] : column_values.values) {
            if (learned == name) {
                return value;
            }
        }
    }
    FAIL("nothing learned for " << column << " under " << name);
    return duckdb::Value();
}

/// What a chain learned, and how many statements DuckDB ran for it.
struct Logged {
    Learning learning;
    std::size_t statements = 0;
};

/// Learn a chain over a query, with the queries DuckDB runs logged.
/// @param con The connection.
/// @param sql The input.
/// @param steps The chain.
/// @return What it learned, and how many statements ran (a tree's text is
///     empty in DuckDB's query log).
Logged learn_logged(duckdb::Connection &con, std::string_view sql,
                    std::span<const sq::step::Step *const> steps) {
    const Input input = sq::compose::input(con, sql);
    Inspections memory;
    REQUIRE(!con.Query("CALL enable_logging('QueryLog')")->HasError());
    Learning learning = sq::compose::learn_chain(con, input, steps, memory);
    REQUIRE(!con.Query("CALL disable_logging()")->HasError());
    const auto logged =
        con.Query("SELECT count(*) FROM duckdb_logs WHERE type = 'QueryLog' AND message = ''");
    REQUIRE(!logged->HasError());
    const auto statements = logged->Fetch()->GetValue(0, 0).GetValue<std::int64_t>();
    REQUIRE(!con.Query("CALL truncate_duckdb_logs()")->HasError());
    return {.learning = std::move(learning), .statements = static_cast<std::size_t>(statements)};
}

/// Return the passes as `(run, position, step, stage, reason)` text, each.
std::vector<std::string> passes_of(const Learning &learning) {
    std::vector<std::string> out;
    out.reserve(learning.passes.size());
    for (const Pass &pass : learning.passes) {
        out.push_back(std::to_string(pass.run) + " " + std::to_string(pass.position) + " " +
                      pass.step + " " + pass.stage + ": " + pass.reason);
    }
    return out;
}

/// Return a statement's stages, by name, in order.
std::vector<std::string> stages_of(const duckdb::SelectStatement &statement) {
    std::vector<std::string> stages;
    for (const auto &[name, info] : statement.node->cte_map.map) {
        stages.push_back(name.GetIdentifierName());
    }
    return stages;
}

/// Return the aliases of a stage's select list, in order.
std::vector<std::string> aliases_of(const duckdb::SelectStatement &statement,
                                    std::string_view stage) {
    const auto &map = statement.node->cte_map.map;
    const auto found = map.find(duckdb::Identifier(stage));
    REQUIRE(found != map.end());
    std::vector<std::string> aliases;
    for (const auto &item : found->second->query_node->Cast<duckdb::SelectNode>().select_list) {
        aliases.push_back(item->GetAlias().GetIdentifierName());
    }
    return aliases;
}

/// The data the dynamic chains read: a text column and a number.
constexpr std::string_view cities =
    "SELECT * FROM (VALUES ('oslo', 1.0), ('rome', 2.0), ('oslo', 4.0), ('bern', 9.0)) "
    "t(city, x)";

/// sqlearn's tests check built-in steps' declarations: the release build
/// they run does not by itself.
const bool built_ins_checked = (sq::compose::check_built_ins(true), true);

/// The same data, its number a DOUBLE.
constexpr std::string_view doubles =
    "SELECT * FROM (VALUES ('oslo', 1.0::DOUBLE), ('rome', 2.0), ('oslo', 4.0), ('bern', 9.0)) "
    "t(city, x)";

} // namespace

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each value is numpy's
// for the rows its test writes.

TEST_CASE("a chain of static steps learns in one statement", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Learner centre("centre", {{"mean", mean_of}}, {"x"});
    const Learner spread("spread", {{"mean", mean_of}, {"std", std_of}}, {"x"});
    const Learner middle("middle", {{"median", median_of}}, {"x"});
    const std::vector<const sq::step::Step *> steps{&centre, &spread, &middle};
    const auto [learning, statements] =
        learn_logged(con, "SELECT * FROM (VALUES (1.0), (2.0), (6.0)) t(x)", steps);
    CHECK(statements == 1);
    CHECK(learning.runs.count == 1);
    REQUIRE(learning.values.size() == 3);
    // numpy: x = [1, 2, 6]; mean 3; centred [-2, -1, 3], mean 0, std
    // sqrt(14 / 3); centred again, the median -1.
    CHECK(learned_value(learning.values.at(0), "x", "mean") == duckdb::Value::DOUBLE(3.0));
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(0.0));
    const double deviation = learned_value(learning.values.at(1), "x", "std").GetValue<double>();
    CHECK(std::abs(deviation - std::sqrt(14.0 / 3.0)) <= 4e-16 * std::sqrt(14.0 / 3.0));
    CHECK(learned_value(learning.values.at(2), "x", "median") == duckdb::Value::DOUBLE(-1.0));
}

TEST_CASE("a step after a dynamic step learns from its applied output", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    // No columns named: it reads every column, the created ones included, so
    // it waits for the encoder (ADR 0074).
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> steps{&encode, &centre};
    const auto [learning, statements] = learn_logged(con, cities, steps);
    CHECK(statements == 2);
    CHECK(learning.runs.count == 2);
    REQUIRE(learning.runs.steps.size() == 2);
    CHECK(learning.runs.steps.at(0).learn_run == 0);
    CHECK(learning.runs.steps.at(1).learn_run == 1);
    // numpy: city one-hot over [oslo, rome, oslo, bern], sorted bern, oslo,
    // rome: means 0.25, 0.5, 0.25; x [1, 2, 4, 9], mean 4.
    const Values &means = learning.values.at(1);
    REQUIRE(means.size() == 4);
    // The created columns take the encoded column's place.
    CHECK(means.at(0).column == "city_bern");
    CHECK(means.at(3).column == "x");
    CHECK(learned_value(means, "x", "mean") == duckdb::Value::DOUBLE(4.0));
    CHECK(learned_value(means, "city_bern", "mean") == duckdb::Value::DOUBLE(0.25));
    CHECK(learned_value(means, "city_oslo", "mean") == duckdb::Value::DOUBLE(0.5));
    CHECK(learned_value(means, "city_rome", "mean") == duckdb::Value::DOUBLE(0.25));
}

TEST_CASE("a static step on another column shares the dynamic step's run", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Learner centre("centre", {{"mean", mean_of}}, {"x"});
    const std::vector<const sq::step::Step *> steps{&encode, &centre};
    const auto [learning, statements] = learn_logged(con, cities, steps);
    // Both learn in the first statement; the output needs the encoder's
    // columns, read in the run after.
    CHECK(statements == 1);
    CHECK(learning.runs.count == 2);
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(4.0));
}

TEST_CASE("a dynamic step's to_apply is called only with real values", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> steps{&encode, &centre};
    const auto [learning, statements] = learn_logged(con, cities, steps);
    (void)statements;
    // Applied once, in the second run, with what it learned.
    CHECK(encode.given() == std::vector<bool>{true});

    const Input input = sq::compose::input(con, cities);
    const auto statement = sq::compose::apply_chain(con, input, steps, learning.values);
    CHECK(encode.given() == std::vector<bool>{true, true});
    const auto result = con.Query(sq::compose::apply_sql(*statement, con));
    REQUIRE_FALSE(result->HasError());
    std::vector<std::string> names;
    for (const auto &name : result->GetNames()) {
        names.push_back(name.GetIdentifierName());
    }
    CHECK(names == std::vector<std::string>{"city_bern", "city_oslo", "city_rome", "x"});
}

TEST_CASE("the passes name their reasons", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    constexpr std::string_view data = "SELECT * FROM (VALUES (1.0), (2.0), (6.0)) t(x)";
    Inspections memory;
    const Input input = sq::compose::input(con, data);

    const Learner scale("scale", {{"mean", mean_of}, {"std", std_of}}, {"x"});
    const std::vector<const sq::step::Step *> scaler{&scale};
    // The mean and the rows read with the standard deviation's first pass.
    CHECK(
        passes_of(sq::compose::learn_chain(con, input, scaler, memory)) ==
        std::vector<std::string>{"0 1 scale l01_scale_mean: the learn stage",
                                 "0 1 scale l01_scale_var: the standard deviation's second pass"});

    const Learner median("median", {{"median", median_of}}, {"x"});
    const std::vector<const sq::step::Step *> sorted{&scale, &median};
    CHECK(passes_of(sq::compose::learn_chain(con, input, sorted, memory)) ==
          std::vector<std::string>{
              "0 1 scale l01_scale_mean: the learn stage",
              "0 1 scale l01_scale_var: the standard deviation's second pass",
              "0 2 median l02_median: the learn stage",
              "0 2 median l02_median_quantile_tally: the exact quantiles' counts",
              "0 2 median l02_median_quantile: the exact quantiles' sort"});

    const Learner nested("nested", {{"mean", centred_mean_of}}, {"x"});
    const std::vector<const sq::step::Step *> levels{&nested};
    CHECK(passes_of(sq::compose::learn_chain(con, input, levels, memory)) ==
          std::vector<std::string>{
              "0 1 nested l01_nested: level 2 of nested aggregates",
              "0 1 nested l01_nested_quantile_tally: the exact quantiles' counts",
              "0 1 nested l01_nested_quantile: the exact quantiles' sort"});

    // A second run reports its passes as its own.
    const Input text = sq::compose::input(con, cities);
    const Categories encode("city");
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> runs{&encode, &centre};
    CHECK(passes_of(sq::compose::learn_chain(con, text, runs, memory)) ==
          std::vector<std::string>{"0 1 categories l01_categories: the learn stage",
                                   "1 2 centre l02_centre: the learn stage"});
}

TEST_CASE("every learned value of a chain reads back as learned alone", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    Inspections memory;
    const Categories encode("city");
    const Learner middle("middle", {{"median", median_of}}, {"x"});
    const Learner centre("centre", {{"mean", mean_of}, {"std", std_of}});
    const std::vector<const sq::step::Step *> steps{&encode, &middle, &centre};
    const Input input = sq::compose::input(con, cities);
    const Learning learning = sq::compose::learn_chain(con, input, steps, memory);
    REQUIRE(learning.values.size() == 3);

    // Each step learned alone on the earlier steps' applied output, written
    // to a table, learns what the chain learned for it.
    for (std::size_t at = 0; at < steps.size(); ++at) {
        INFO("step " << at + 1);
        const auto before = std::span<const sq::step::Step *const>(steps).first(at);
        std::string source(cities);
        if (at > 0) {
            const auto statement = sq::compose::apply_chain(
                con, input, before, std::span<const Values>(learning.values).first(at));
            const std::string table = "written_" + std::to_string(at);
            REQUIRE_FALSE(con.Query("CREATE TABLE " + table + " AS " +
                                    sq::compose::apply_sql(*statement, con))
                              ->HasError());
            source = "SELECT * FROM " + table;
        }
        const Input written = sq::compose::input(con, source);
        const std::array<const sq::step::Step *, 1> alone{steps.at(at)};
        const Learning one = sq::compose::learn_chain(con, written, alone, memory);
        REQUIRE(one.values.size() == 1);
        CHECK(one.values.front().size() == learning.values.at(at).size());
        for (std::size_t column = 0; column < one.values.front().size(); ++column) {
            const auto &mine = one.values.front().at(column);
            const auto &chained = learning.values.at(at).at(column);
            CHECK(mine.column == chained.column);
            REQUIRE(mine.values.size() == chained.values.size());
            for (std::size_t value = 0; value < mine.values.size(); ++value) {
                CHECK(mine.values.at(value).first == chained.values.at(value).first);
                CHECK(mine.values.at(value).second == chained.values.at(value).second);
            }
        }
    }
}

TEST_CASE("a step whose kind differs on the real columns waits for a run", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // Inspected static on `a`, odd needs b's mean itself: in the run it
    // learns in it is not applied, and the mean of a after it waits a run
    // rather than learn from a not yet centred.
    const Odd odd;
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"a"});
    const std::vector<const sq::step::Step *> steps{&odd, &centre};
    const auto [learning, statements] =
        learn_logged(con, "SELECT * FROM (VALUES (1.0, 10.0), (3.0, 30.0)) t(a, b)", steps);
    CHECK(statements == 2);
    CHECK(learning.runs.count == 2);
    CHECK(learning.runs.steps.at(0).learn_run == 0);
    CHECK(learning.runs.steps.at(0).apply_run == 1);
    CHECK(learning.runs.steps.at(1).learn_run == 1);
    CHECK(learned_value(learning.values.at(0), "a", "mean") == duckdb::Value::DOUBLE(2.0));
    CHECK(learned_value(learning.values.at(0), "b", "mean") == duckdb::Value::DOUBLE(20.0));
    // a - 2 is [-1, 1].
    CHECK(learned_value(learning.values.at(1), "a", "mean") == duckdb::Value::DOUBLE(0.0));
}

TEST_CASE("a step that learned needing its values gets them when a later run applies it",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // odd learns in run 0 beside the encoder, nothing there reading it, and
    // needs b's mean itself; the centre, reading every column, waits for the
    // encoder, so run 1 applies odd from what it learned, with its values.
    const Categories encode("city");
    const Odd odd(std::vector<std::string>{"a", "b"});
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> steps{&encode, &odd, &centre};
    const auto [learning, statements] = learn_logged(
        con, "SELECT * FROM (VALUES ('oslo', 1.0, 10.0), ('rome', 3.0, 50.0)) t(city, a, b)",
        steps);
    CHECK(statements == 2);
    CHECK(learning.runs.steps.at(1).learn_run == 0);
    CHECK(learning.runs.steps.at(2).learn_run == 1);
    CHECK(learned_value(learning.values.at(1), "b", "mean") == duckdb::Value::DOUBLE(30.0));
    // b - 30 is [-20, 20].
    CHECK(learned_value(learning.values.at(2), "b", "mean") == duckdb::Value::DOUBLE(0.0));
}

TEST_CASE("a built-in dynamic step making columns of a type it does not declare",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // The encoder (built in, as a C++ step is unless it says otherwise) says
    // it creates text and creates numbers: a numeric step after it is
    // planned beside it on what it says (#126 G3).
    const Categories encode("city", duckdb::LogicalType::VARCHAR);
    const Learner centre("centre", {{"mean", mean_of}}, sq::select::Selector::numeric());
    const std::vector<const sq::step::Step *> steps{&encode, &centre};
    // Checked (sqlearn's tests, a build without NDEBUG): raised as sqlearn's
    // bug.
    const Input input = sq::compose::input(con, cities);
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("the chain learned");
    } catch (const sq::core::StepError &error) {
        FAIL("a built-in step's lie raised as the user's: " << error.what());
    } catch (const sq::core::Error &error) {
        CHECK(std::string(error.what()) ==
              "categories (step 1) made the column 'city_bern' of type DOUBLE, but declares "
              "that it creates VARCHAR. It is a built-in step (categories).");
        CHECK(error.why() == "this is sqlearn's bug, not a mistake in your pipeline.");
        CHECK(error.fix().ends_with(" with the call: categories."));
    }

    // Unchecked (a release build, the user's): never an error. The numeric
    // step learns again once the encoder applies, on its columns too, so its
    // values are those learned step by step (ADR 0074).
    sq::compose::check_built_ins(false);
    const auto [learning, statements] = learn_logged(con, cities, steps);
    sq::compose::check_built_ins(true);
    CHECK(statements == 2);
    CHECK(learning.runs.steps.at(1).learn_run == 1);
    const Values &means = learning.values.at(1);
    REQUIRE(means.size() == 4);
    CHECK(learned_value(means, "city_oslo", "mean") == duckdb::Value::DOUBLE(0.5));
    CHECK(learned_value(means, "x", "mean") == duckdb::Value::DOUBLE(4.0));
}

TEST_CASE("a dynamic step's declared type is compared as a type, never as text",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // DECIMAL(18,3) and DECIMAL(38,10) are two types; DOUBLE declared is
    // DOUBLE made, whatever its spelling was.
    const Rewrite wide("x", duckdb::LogicalType::DECIMAL(18, 3),
                       {.creates = duckdb::LogicalType::DECIMAL(38, 10),
                        .keeps_inputs = false,
                        .states_keeps_inputs = false,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> steps{&wide, &centre};
    CHECK(
        refused(con, doubles, steps)
            .starts_with(
                "rewrite (step 1) made the column 'x' of type DECIMAL(18,3), but declares that it "
                "creates DECIMAL(38,10).\n"));
}

TEST_CASE("a dynamic step writing back a column while it says keeps_inputs is false is refused",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // It says x is gone once it applies, and writes x back (#126 G4).
    const Rewrite back("x", duckdb::LogicalType::DOUBLE,
                       {.creates = {},
                        .keeps_inputs = false,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&back, &centre};
    CHECK(refused(con, doubles, steps) ==
          "rewrite (step 1) writes the column 'x' back under its own name, but declares "
          "keeps_inputs = False.\n"
          "the planner takes each column a dynamic step reads as gone once it applies when it "
          "declares keeps_inputs = False: it declared False and made 'x' again, of type "
          "DOUBLE.\n"
          "declare keeps_inputs = True when it writes each column it reads back, of that "
          "column's type; otherwise leave keeps_inputs unset, or give the output a label of "
          "its own.");
}

TEST_CASE("a dynamic step with keeps_inputs unset may write a column back as one it creates",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // Unset is no statement: x written back is one of the columns it
    // creates, of the type it declares; centred after it, x * 1 is [1, 2,
    // 4, 9], mean 4.
    const Rewrite back("x", duckdb::LogicalType::DOUBLE,
                       {.creates = duckdb::LogicalType::DOUBLE,
                        .keeps_inputs = false,
                        .states_keeps_inputs = false,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&back, &centre};
    const auto [learning, statements] = learn_logged(con, doubles, steps);
    CHECK(statements == 2);
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(4.0));

    // Of another type than it declares, it is refused as any created column.
    const Rewrite text("x", duckdb::LogicalType::VARCHAR,
                       {.creates = duckdb::LogicalType::DOUBLE,
                        .keeps_inputs = false,
                        .states_keeps_inputs = false,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> lying{&text, &centre};
    CHECK(refused(con, doubles, lying)
              .starts_with("rewrite (step 1) made the column 'x' of type VARCHAR, but declares "
                           "that it creates "
                           "DOUBLE.\n"));
}

TEST_CASE("a dynamic step saying keeps_inputs is true must write each column back as it was",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    // Truthful: x back as DOUBLE, the centre learning in the run after.
    const Rewrite same("x", duckdb::LogicalType::DOUBLE,
                       {.creates = {},
                        .keeps_inputs = true,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> truthful{&same, &centre};
    const auto [learning, statements] = learn_logged(con, doubles, truthful);
    CHECK(statements == 2);
    CHECK(learning.runs.count == 2);
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(4.0));

    // Back as another type: the planner had it of its own type.
    const Rewrite text("x", duckdb::LogicalType::VARCHAR,
                       {.creates = {},
                        .keeps_inputs = true,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> retyped{&text, &centre};
    CHECK(refused(con, doubles, retyped) ==
          "rewrite (step 1) declares keeps_inputs = True, but wrote the column 'x' back as "
          "VARCHAR, not DOUBLE.\n"
          "the planner takes each column a dynamic step reads as written back under its own "
          "name, of the type it keeps, when it declares keeps_inputs = True: it declared True "
          "and 'x' came back VARCHAR, not DOUBLE.\n"
          "write 'x' back as DOUBLE, or leave keeps_inputs unset so it counts as one of the "
          "columns it creates.");

    // Not back at all: its output is labelled, so x is gone, x_flag made.
    const Rewrite gone("x", duckdb::LogicalType::DOUBLE,
                       {.creates = {},
                        .keeps_inputs = true,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "flag",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> missing{&gone, &centre};
    CHECK(refused(con, doubles, missing) ==
          "rewrite (step 1) declares keeps_inputs = True, but did not write the column 'x' "
          "back.\n"
          "the planner takes each column a dynamic step reads as written back under its own "
          "name, of the type it keeps, when it declares keeps_inputs = True: it declared True "
          "and 'x' is gone after it.\n"
          "declare keeps_inputs = False, or return the column under its own name (the label "
          "\"\").");
}

TEST_CASE("a dynamic step saying copies_inputs must make a copy of each column it reads",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Learner centre("centre", {{"mean", mean_of}});
    // Truthful: with keep, x_copy is x as DOUBLE; centred after it, its mean
    // is 4.
    const Rewrite copy("x", duckdb::LogicalType::DOUBLE,
                       {.creates = duckdb::LogicalType::INTEGER,
                        .keeps_inputs = false,
                        .states_keeps_inputs = true,
                        .keep = true,
                        .copies_inputs = true,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const Learner after("centre", {{"mean", mean_of}}, sq::select::Selector::numeric());
    const std::vector<const sq::step::Step *> truthful{&copy, &after};
    const auto [learning, statements] = learn_logged(con, doubles, truthful);
    CHECK(statements == 2);
    CHECK(learned_value(learning.values.at(1), "x_copy", "mean") == duckdb::Value::DOUBLE(4.0));

    // Its one new column is text, the type it creates: no copy of x.
    const Rewrite none("x", duckdb::LogicalType::VARCHAR,
                       {.creates = duckdb::LogicalType::VARCHAR,
                        .keeps_inputs = false,
                        .states_keeps_inputs = true,
                        .keep = true,
                        .copies_inputs = true,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> lying{&none, &centre};
    CHECK(refused(con, doubles, lying) ==
          "rewrite (step 1) declares copies_inputs = True, but made no copy of the column 'x', "
          "of type DOUBLE.\n"
          "the planner takes a dynamic step with keep to make a copy of each column it reads, "
          "of the type it keeps, when it declares copies_inputs = True: it declared True and "
          "made no new column of type DOUBLE from 'x'.\n"
          "declare copies_inputs = False, or make the copy.");

    // A copy it does not declare is a column of another type than it creates.
    const Rewrite hidden("x", duckdb::LogicalType::DOUBLE,
                         {.creates = duckdb::LogicalType::INTEGER,
                          .keeps_inputs = false,
                          .states_keeps_inputs = true,
                          .keep = true,
                          .copies_inputs = false,
                          .label = "",
                          .kept = {},
                          .more_on = "",
                          .none_on = ""});
    const std::vector<const sq::step::Step *> undeclared{&hidden, &centre};
    CHECK(refused(con, doubles, undeclared) ==
          "rewrite (step 1) made the column 'x_copy' of type DOUBLE, but declares that it "
          "creates INTEGER.\n"
          "the planner chooses which later steps read a dynamic step's columns by the type it "
          "declares in creates: it declared INTEGER and made DOUBLE.\n"
          "declare creates as DOUBLE, the type it makes, or leave creates unset so its columns "
          "may be of any type. If it is a copy of a column it reads, declare copies_inputs = "
          "True.");
}

TEST_CASE("a step may say the type it writes a column back as", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    // x is DECIMAL(2,1) and comes back DOUBLE, as the imputer's numeric
    // fills do: said so, it learns, the centre on x as DOUBLE, mean 4.
    const Rewrite said("x", duckdb::LogicalType::DOUBLE,
                       {.creates = {},
                        .keeps_inputs = true,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = duckdb::LogicalType::DOUBLE,
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> truthful{&said, &centre};
    const auto [learning, statements] = learn_logged(con, cities, truthful);
    CHECK(statements == 2);
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(4.0));

    // Not said: the column's own type, DECIMAL(2,1), is expected.
    const Rewrite unsaid("x", duckdb::LogicalType::DOUBLE,
                         {.creates = {},
                          .keeps_inputs = true,
                          .states_keeps_inputs = true,
                          .keep = false,
                          .copies_inputs = false,
                          .label = "",
                          .kept = {},
                          .more_on = "",
                          .none_on = ""});
    const std::vector<const sq::step::Step *> lying{&unsaid, &centre};
    CHECK(refused(con, cities, lying)
              .starts_with(
                  "rewrite (step 1) declares keeps_inputs = True, but wrote the column 'x' back as "
                  "DOUBLE, not DECIMAL(2,1).\n"));
}

TEST_CASE("a copy is looked for among the outputs of its own column", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // x gives two DOUBLE outputs, y none: two DOUBLE columns made, but no
    // copy of y among y's outputs.
    const Rewrite partial(std::vector<std::string>{"x", "y"}, duckdb::LogicalType::DOUBLE,
                          {.creates = {},
                           .keeps_inputs = false,
                           .states_keeps_inputs = true,
                           .keep = true,
                           .copies_inputs = true,
                           .label = "",
                           .kept = {},
                           .more_on = "x",
                           .none_on = "y"});
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> steps{&partial, &centre};
    CHECK(
        refused(con, "SELECT * FROM (VALUES (1.0::DOUBLE, 2.0::DOUBLE), (3.0, 4.0)) t(x, y)", steps)
            .starts_with("rewrite (step 1) declares copies_inputs = True, but made no copy "
                         "of the column 'y', of type DOUBLE.\n"));
}

TEST_CASE("each output is the column's it comes from, two read columns side by side",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    constexpr std::string_view pair =
        "SELECT * FROM (VALUES (1.0::DOUBLE, 2.0::DOUBLE), (3.0, 6.0)) t(x, y)";
    const Learner centre("centre", {{"mean", mean_of}});
    // Both written back as they were: true, so it learns; x mean 2, y 4.
    const Rewrite back(std::vector<std::string>{"x", "y"}, duckdb::LogicalType::DOUBLE,
                       {.creates = {},
                        .keeps_inputs = true,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> written{&back, &centre};
    const auto [learning, statements] = learn_logged(con, pair, written);
    CHECK(statements == 2);
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(2.0));
    CHECK(learned_value(learning.values.at(1), "y", "mean") == duckdb::Value::DOUBLE(4.0));

    // x written back with a second output, y given none: y is the one not
    // written back, though the outputs reach it in a row.
    const Rewrite uneven(std::vector<std::string>{"x", "y"}, duckdb::LogicalType::DOUBLE,
                         {.creates = duckdb::LogicalType::DOUBLE,
                          .keeps_inputs = true,
                          .states_keeps_inputs = true,
                          .keep = false,
                          .copies_inputs = false,
                          .label = "",
                          .kept = {},
                          .more_on = "x",
                          .none_on = "y"});
    const std::vector<const sq::step::Step *> lying{&uneven, &centre};
    CHECK(refused(con, pair, lying)
              .starts_with(
                  "rewrite (step 1) declares keeps_inputs = True, but did not write the column 'y' "
                  "back.\n"));
}

namespace {

/// Return a call's text: its column and its mean, `ref` for a reference.
std::vector<std::string> calls_of(const Branchy &step) {
    std::vector<std::string> out;
    for (const auto &[column, mean] : step.calls()) {
        out.push_back(column + " " + (mean ? mean->ToString() : "ref"));
    }
    return out;
}

} // namespace

/// The data of the branch: x's mean is 2.5, y's 15.
constexpr std::string_view branching =
    "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE), (2.0, 20.0), (3.0, 10.0), (4.0, 20.0)) "
    "t(x, y)";

TEST_CASE("a step its real values show dynamic learns again, as dynamic, with every step after it",
          "[compose][runs]") {
    // Inspected static, branchy doubles x when its mean is 2.5, which the run
    // learning it with references cannot show: once its values are read it
    // and every step after it learn again, it as dynamic in a run of its own;
    // late, on y alone, waits for every step before it to apply.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"y"});
    const Branchy branchy({"x"}, std::nullopt);
    const Learner after("after", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const Learner late("late", {{"mean", mean_of}}, std::vector<std::string>{"y"});
    const std::vector<const sq::step::Step *> steps{&centre, &branchy, &after, &late};
    const auto [learning, statements] = learn_logged(con, branching, steps);
    CHECK(statements == 3);
    CHECK(learning.runs.count == 3);
    CHECK(learning.runs.feed_run == 2);
    const std::array<std::array<int, 2>, 4> runs{{{0, 0}, {1, 2}, {2, 2}, {2, 2}}};
    for (std::size_t at = 0; at < runs.size(); ++at) {
        INFO("step " << at);
        CHECK(learning.runs.steps.at(at).learn_run == runs.at(at).at(0));
        CHECK(learning.runs.steps.at(at).apply_run == runs.at(at).at(1));
    }
    CHECK(learning.runs.steps.at(0).kind == Kind::stable);
    CHECK(learning.runs.steps.at(1).kind == Kind::dynamic);
    CHECK(learning.runs.steps.at(2).kind == Kind::stable);
    CHECK(learning.kinds == std::vector<std::optional<Kind>>{Kind::stable, Kind::dynamic,
                                                             Kind::stable, Kind::stable});
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(2.5));
    // x * 2, not x - 2.5.
    CHECK(learned_value(learning.values.at(2), "x", "mean") == duckdb::Value::DOUBLE(5.0));
    CHECK(learned_value(learning.values.at(3), "y", "mean") == duckdb::Value::DOUBLE(0.0));
    // The run's answer to the references, the check's one answer to the real
    // values (no value named: it is not declared), and the answer the run
    // applying it gives.
    const auto calls = calls_of(branchy);
    REQUIRE(calls.size() >= 3);
    CHECK(std::vector<std::string>(calls.end() - 3, calls.end()) ==
          std::vector<std::string>{"x ref", "x 2.5", "x 2.5"});
}

TEST_CASE("a step learning again forgets the answers kept for the steps after it",
          "[compose][runs]") {
    // typed's answer to x is x + 1 while branchy's output is a number, from
    // references; once branchy's real values make x text, typed answers
    // length(x), never its first answer kept.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Branchy branchy({"x"}, std::nullopt, 2.5, Branchy::On::text);
    const Typed typed;
    const Learner after("after", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&branchy, &typed, &after};
    const Input input = sq::compose::input(con, branching);
    Inspections memory;
    const auto learning = sq::compose::learn_chain(con, input, steps, memory);
    // length('2.0'), length('4.0'), ...
    CHECK(learned_value(learning.values.at(2), "x", "mean") == duckdb::Value::DOUBLE(3.0));
    CHECK(learning.runs.steps.at(0).kind == Kind::dynamic);
}

TEST_CASE("a user's step declared static whose real values change its answer is refused",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Branchy branchy({"x"}, Kind::stable);
    const Learner after("after", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&branchy, &after};
    CHECK(refused(con, branching, steps) ==
          "branchy (step 1) is declared static, but its to_apply() uses learned.mean, which is "
          "only known after learning.\n"
          "a step that needs learned values to write its SQL is dynamic.\n"
          "remove static=True (sqlearn will then detect it), or set dynamic=True.");
}

TEST_CASE("a user's step declared static raising on its real values raises its own error",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Branchy branchy({"x"}, Kind::stable, 2.5, Branchy::On::raises);
    const Learner after("after", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&branchy, &after};
    CHECK(refused(con, branching, steps) == "branchy refuses its mean.\nit is the branch.\n"
                                            "learn another.");
}

TEST_CASE("a user's step last in its run is checked on the answers it gave each column's "
          "references, never asked again",
          "[compose][runs]") {
    // Last, nothing reads it: its answers to the references (x - l01.v1 and
    // y - l01.v3, each its own column's high) are what its real values are
    // checked against, with one call each to the real values; it is static.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Range range({"x", "y"}, true, std::nullopt);
    const std::vector<const sq::step::Step *> steps{&range};
    const Input input = sq::compose::input(con, branching);
    Inspections memory;
    (void)sq::compose::learn_chain(con, input, steps, memory);
    (void)range.taken();
    // Inspected once, remembered: the second learn ends with the run's
    // answers to the references, then the check's one answer to each
    // column's real values, never asked again.
    const auto learning = sq::compose::learn_chain(con, input, steps, memory);
    const auto taken = range.taken();
    REQUIRE(taken.size() >= 4);
    CHECK(std::vector<std::string>(taken.end() - 4, taken.end()) ==
          std::vector<std::string>{"x ref", "y ref", "x 4.0", "y 20.0"});
    CHECK(learning.runs.count == 1);
    CHECK(learning.kinds == std::vector<std::optional<Kind>>{Kind::stable});
    REQUIRE(learning.answers.size() == 1);
    REQUIRE(learning.answers.front().size() == 2);
    CHECK(learning.answers.front().at(0).first == "x");
    CHECK(learning.answers.front().at(1).first == "y");
}

TEST_CASE("a step reading 44 columns applies each from its own two values", "[compose][runs]") {
    // No count bounds the columns a step reads (ADR 0098): c<i> holds i and
    // 2i + 1, so c<i> - high is -(i + 1) or 0, its mean -(i + 1) / 2, read
    // from slot 2i + 1 alone.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    std::string first = "SELECT ";
    std::string second = " UNION ALL SELECT ";
    for (int at = 0; at < 44; ++at) {
        first +=
            (at == 0 ? "" : ", ") + std::to_string(at) + ".0::DOUBLE AS c" + std::to_string(at);
        second += (at == 0 ? "" : ", ") + std::to_string(2 * at + 1) + ".0";
    }
    for (const bool user : {false, true}) {
        INFO("a user's step: " << user);
        const Range range({}, user, user ? std::nullopt : std::optional(Kind::stable));
        const Learner after("after", {{"mean", mean_of}});
        const std::vector<const sq::step::Step *> steps{&range, &after};
        const Input input = sq::compose::input(con, first + second);
        Inspections memory;
        const auto learning = sq::compose::learn_chain(con, input, steps, memory);
        REQUIRE(learning.values.at(1).size() == 44);
        for (int at = 0; at < 44; ++at) {
            CHECK(learned_value(learning.values.at(1), "c" + std::to_string(at), "mean") ==
                  duckdb::Value::DOUBLE(-(at + 1) / 2.0));
        }
        CHECK(learning.runs.count == 1);
    }
}

TEST_CASE("a chain of 44 user's steps learns in one statement", "[compose][runs]") {
    // No count bounds a chain (ADR 0098): each user's step's entries, its
    // answers and its kind, kept for every one of them.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    std::vector<std::unique_ptr<Range>> made;
    std::vector<const sq::step::Step *> steps;
    for (int at = 0; at < 44; ++at) {
        made.push_back(std::make_unique<Range>(std::vector<std::string>{"x"}, true));
        steps.push_back(made.back().get());
    }
    const Input input = sq::compose::input(con, branching);
    Inspections memory;
    CHECK(sq::compose::learn_statement(con, input, steps, memory) != nullptr);
    // 44 user's steps learning nothing before one that learns: each applied
    // in run 0, its answers kept.
    std::vector<std::unique_ptr<Typed>> idle;
    std::vector<const sq::step::Step *> before;
    for (int at = 0; at < 44; ++at) {
        idle.push_back(std::make_unique<Typed>());
        before.push_back(idle.back().get());
    }
    before.push_back(steps.front());
    const auto statement = sq::compose::learn_statement(con, input, before, memory);
    REQUIRE(statement);
    CHECK(stages_of(*statement).size() == 46);
    const auto learning = sq::compose::learn_chain(con, input, steps, memory);
    REQUIRE(learning.values.size() == 44);
    // x - 4 is [-3, 0]: every high after the first is 0.
    CHECK(learned_value(learning.values.at(0), "x", "high") == duckdb::Value::DOUBLE(4.0));
    CHECK(learned_value(learning.values.at(43), "x", "high") == duckdb::Value::DOUBLE(0.0));
    CHECK(learned_value(learning.values.at(43), "x", "low") == duckdb::Value::DOUBLE(-3.0));
    CHECK(learning.runs.count == 1);
}

TEST_CASE("a run's walk ends after the last step that may learn in it", "[compose][runs]") {
    // Only the encoder learns: run 0's statement holds the input, the
    // encoder's learn stage and the stage passing on what it leaves, no
    // stage of typed after it, which learns nothing.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Typed typed;
    const std::vector<const sq::step::Step *> steps{&encode, &typed};
    const Input input =
        sq::compose::input(con, "SELECT x, x * 10 AS y, city FROM (" + std::string(cities) + ")");
    Inspections memory;
    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    CHECK(stages_of(*statement) ==
          std::vector<std::string>{"source", "l01_categories", "s01_categories"});
    // The stage passing on what the encoder leaves holds x and y, each named.
    CHECK(aliases_of(*statement, "s01_categories") == std::vector<std::string>{"x", "y"});
}

TEST_CASE("a statement's depth is its deepest stage's and DuckDB's two levels beyond",
          "[compose][runs][depth]") {
    // The input one level, a stage one more than the deepest stage it reads,
    // two when it joins (a data stage beside its learn stage).
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, branching);
    Inspections memory;
    // source 1, l01 2, s01 (source and l01) 4, l02 5: 7.
    const Learner first("first", {{"mean", mean_of}});
    const Learner second("second", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> two{&first, &second};
    const auto learn = sq::compose::learn_statement(con, input, two, memory);
    REQUIRE(learn);
    CHECK(sq::compose::depth_of(*learn) == 7);
    // A mode's stage reads the data three subqueries deep (the stacked
    // branch, the counts, the values), each bound one level within the one
    // around it: source 1, the mode's stage 1 + 3 + 1 = 5, l01 (source and
    // the mode's stage) 7: 9.
    const Learner mode(
        "mode", {{"mode", [](const Field &x) { return agg_of("mode", sq::expr::column(x.name)); }}},
        std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> modal{&mode};
    const auto moded = sq::compose::learn_statement(con, input, modal, memory);
    REQUIRE(moded);
    CHECK(sq::compose::depth_of(*moded) == 9);
}

TEST_CASE("a user's step's column that learned nothing keeps the run's answer, asked nothing "
          "more",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Range range({"x", "y"}, true, std::nullopt, "y");
    const std::vector<const sq::step::Step *> steps{&range};
    const Input input = sq::compose::input(con, branching);
    Inspections memory;
    (void)sq::compose::learn_chain(con, input, steps, memory);
    (void)range.taken();
    const auto learning = sq::compose::learn_chain(con, input, steps, memory);
    // The run's answers, then x's check alone: y learned nothing, so the
    // run's answer is its answer to the real values.
    const auto taken = range.taken();
    REQUIRE(taken.size() >= 3);
    CHECK(std::vector<std::string>(taken.end() - 3, taken.end()) ==
          std::vector<std::string>{"x ref", "y ref", "x 4.0"});
    REQUIRE(learning.answers.size() == 1);
    REQUIRE(learning.answers.front().size() == 2);
    CHECK(learning.answers.front().at(0).first == "x");
    CHECK(learning.answers.front().at(1).first == "y");
}

TEST_CASE("only a step declared dynamic is asked its stand-ins again before its first real "
          "answer, once a stage",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(
        con, "SELECT * FROM (VALUES ('oslo', 1.0::DOUBLE, 10.0::DOUBLE), ('rome', 3.0, 50.0)) "
             "t(city, a, b)");
    SECTION("declared dynamic: twice, on its first column alone") {
        const Branchy branchy({"a", "b"}, Kind::dynamic, 1e9);
        const Learner after("after", {{"mean", mean_of}}, std::vector<std::string>{"a"});
        const std::vector<const sq::step::Step *> steps{&branchy, &after};
        Inspections memory;
        (void)sq::compose::learn_chain(con, input, steps, memory);
        const auto calls = calls_of(branchy);
        REQUIRE(calls.size() >= 4);
        const std::vector<std::string> last(calls.end() - 4, calls.end());
        CHECK(last.at(0).starts_with("a "));
        CHECK(last.at(0) == last.at(1));
        CHECK(last.at(0) != "a 2.0");
        CHECK(last.at(2) == "a 2.0");
        CHECK(last.at(3) == "b 30.0");
    }
    SECTION("undeclared, needing its values: never") {
        // Its reference refused on b, it learns needing its values, and the
        // run after applies it with them: b's reference, then its answers to
        // the real values, nothing between.
        const Categories encode("city");
        const Branchy branchy({"a", "b"}, std::nullopt, 1e9, Branchy::On::doubles, "b");
        const Learner centre("centre", {{"mean", mean_of}});
        const std::vector<const sq::step::Step *> steps{&encode, &branchy, &centre};
        Inspections memory;
        const auto learning = sq::compose::learn_chain(con, input, steps, memory);
        CHECK(learning.kinds.at(1) == Kind::dynamic);
        const auto calls = calls_of(branchy);
        REQUIRE(calls.size() >= 3);
        const std::vector<std::string> last(calls.end() - 3, calls.end());
        CHECK(last == std::vector<std::string>{"b ref", "a 2.0", "b 30.0"});
    }
}

TEST_CASE("a step applied in a run after it learned is given its values, those it keeps to "
          "itself left out",
          "[compose][runs]") {
    // Range learns beside the encoder, nothing there reading it; the centre
    // waits a run, which applies range from what it learned.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, cities);
    const Categories encode("city");
    const Learner centre("centre", {{"mean", mean_of}});
    SECTION("its low kept to itself") {
        const Range range({"x"}, false, Kind::stable, "", true);
        const std::vector<const sq::step::Step *> steps{&encode, &range, &centre};
        Inspections memory;
        const auto learning = sq::compose::learn_chain(con, input, steps, memory);
        CHECK(learning.runs.steps.at(1).learn_run == 0);
        CHECK(learning.runs.steps.at(2).learn_run == 1);
        const auto taken = range.taken();
        REQUIRE_FALSE(taken.empty());
        CHECK(taken.back() == "x 9.0");
        // x - 9 is -8, -7, -5, 0.
        CHECK(learned_value(learning.values.at(2), "x", "mean") == duckdb::Value::DOUBLE(-5.0));
    }
    SECTION("nothing learned on its column") {
        const Range range({"x"}, false, Kind::stable, "x");
        const std::vector<const sq::step::Step *> steps{&encode, &range, &centre};
        Inspections memory;
        const auto learning = sq::compose::learn_chain(con, input, steps, memory);
        REQUIRE(learning.values.at(1).size() == 1);
        CHECK(learning.values.at(1).front().column == "x");
        CHECK(learning.values.at(1).front().values.empty());
        CHECK(learned_value(learning.values.at(2), "x", "mean") == duckdb::Value::DOUBLE(4.0));
    }
}

TEST_CASE("a step reading a column no step before it gives is refused, every step before it "
          "applied",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Learner reads("reads", {{"mean", mean_of}}, std::vector<std::string>{"gone"});
    const std::vector<const sq::step::Step *> alone{&reads};
    CHECK(refused(con, branching, alone) ==
          "reads (step 1) reads the column 'gone', which does not reach it.\n"
          "the columns reaching it are: x, y.\n"
          "choose a column the data has, or check how it is spelt.");
}

TEST_CASE("a step reading a column a step not applied changes waits for it", "[compose][runs]") {
    // odd, inspected static on a, needs b's mean itself, so it is not
    // applied in run 0 and a and b wait; centre reads a and c, so it waits,
    // and c with it: last, on c alone, learns c centred, in run 1.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Odd odd(std::vector<std::string>{"a", "b"});
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"a", "c"});
    const Learner last("last", {{"mean", mean_of}}, std::vector<std::string>{"c"});
    const std::vector<const sq::step::Step *> steps{&odd, &centre, &last};
    const auto [learning, statements] = learn_logged(
        con, "SELECT * FROM (VALUES (1.0, 10.0, 100.0), (3.0, 30.0, 300.0)) t(a, b, c)", steps);
    CHECK(statements == 2);
    CHECK(learning.runs.steps.at(1).learn_run == 1);
    CHECK(learning.runs.steps.at(2).learn_run == 1);
    CHECK(learned_value(learning.values.at(1), "c", "mean") == duckdb::Value::DOUBLE(200.0));
    CHECK(learned_value(learning.values.at(2), "c", "mean") == duckdb::Value::DOUBLE(0.0));
}

TEST_CASE("a step that learns in a later run passes on what it leaves, or waits on what it "
          "changes",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input =
        sq::compose::input(con, "SELECT city, x, x * 10 AS y FROM (" + std::string(cities) + ")");
    Inspections memory;
    SECTION("a dynamic step, after another, takes its inputs away") {
        // The second encoder reads x after the first, which it may read the
        // output of: it learns in run 1, and in run 0 the stage after it
        // passes on y alone, which the last step learns from.
        const Categories first("city");
        const Categories second("x");
        const Learner last("last", {{"mean", mean_of}}, std::vector<std::string>{"y"});
        const std::vector<const sq::step::Step *> steps{&first, &second, &last};
        const auto statement = sq::compose::learn_statement(con, input, steps, memory);
        REQUIRE(statement);
        CHECK(stages_of(*statement) == std::vector<std::string>{"source", "l01_categories",
                                                                "s01_categories", "s02_categories",
                                                                "l03_last"});
        CHECK(aliases_of(*statement, "s02_categories") == std::vector<std::string>{"y"});
    }
    SECTION("a dynamic step keeping its inputs passes them on as they are") {
        const Branchy branchy({"x"}, Kind::dynamic, 1e9);
        const Learner after("after", {{"mean", mean_of}}, std::vector<std::string>{"x"});
        const std::vector<const sq::step::Step *> steps{&branchy, &after};
        const auto statement = sq::compose::learn_statement(con, input, steps, memory);
        REQUIRE(statement);
        CHECK(stages_of(*statement) == std::vector<std::string>{"source", "l01_branchy"});
    }
}

TEST_CASE("a dynamic step waiting on a column a step not applied changes takes its inputs away",
          "[compose][runs]") {
    // odd is not applied in run 0, so the encoder of b waits; once applied it
    // takes b away, so the stage after it passes on a and c alone.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Odd odd(std::vector<std::string>{"a", "b"});
    const Categories encode("b");
    const Learner last("last", {{"mean", mean_of}}, std::vector<std::string>{"c"});
    const std::vector<const sq::step::Step *> steps{&odd, &encode, &last};
    const Input input = sq::compose::input(
        con, "SELECT * FROM (VALUES (1.0, 10.0, 100.0), (3.0, 30.0, 300.0)) t(a, b, c)");
    Inspections memory;
    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    const auto stages = stages_of(*statement);
    CHECK(std::ranges::contains(stages, "s02_categories"));
    CHECK(aliases_of(*statement, "s02_categories") == std::vector<std::string>{"a", "c"});
}

TEST_CASE("a step learning nothing applies past a step not applied when its columns reach it",
          "[compose][runs]") {
    // odd, not applied in run 0, changes a and b; typed adds 1 to c, which
    // reaches it, so last learns c + 1 in run 0.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Odd odd(std::vector<std::string>{"a", "b"});
    const Typed typed({"c"});
    const Learner last("last", {{"mean", mean_of}}, std::vector<std::string>{"c"});
    const std::vector<const sq::step::Step *> steps{&odd, &typed, &last};
    const auto [learning, statements] = learn_logged(
        con, "SELECT * FROM (VALUES (1.0, 10.0, 100.0), (3.0, 30.0, 300.0)) t(a, b, c)", steps);
    CHECK(learning.runs.steps.at(2).learn_run == 0);
    CHECK(learned_value(learning.values.at(2), "c", "mean") == duckdb::Value::DOUBLE(201.0));
}

TEST_CASE("a step learning nothing reading a column that does not reach it is refused",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Typed typed({"gone"});
    const Learner after("after", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&typed, &after};
    CHECK(refused(con, branching, steps) ==
          "typed (step 1) reads the column 'gone', which does not reach it.\n"
          "the columns reaching it are: x, y.\n"
          "choose a column the data has, or check how it is spelt.");
}

TEST_CASE("a step reading a column a dynamic step takes away is refused once it applies",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Learner reads("reads", {{"mean", mean_of}}, std::vector<std::string>{"city"});
    const std::vector<const sq::step::Step *> steps{&encode, &reads};
    const Input input = sq::compose::input(con, cities);
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("the chain learned");
    } catch (const sq::core::StepError &error) {
        CHECK(error.position() == 2);
        CHECK(std::string(error.what()) ==
              "reads (step 2) reads the column 'city', which does not reach it.");
    }
}

TEST_CASE("a step learned past a step not applied that reads other columns once it applies "
          "learns again, with every step after it",
          "[compose][runs]") {
    // branchy, needing b's mean, is not applied in run 0 and makes b text
    // once applied; first and second, reading the text columns, learned none
    // in run 0: in run 1 first reads b, so it and every step after it learn
    // again, each once every step before it applies.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Branchy branchy({"a", "b"}, std::nullopt, 30.0, Branchy::On::text, "b", true);
    const Lowest first("first");
    const Lowest second("second");
    const Categories encode("city");
    const Learner late("late", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&branchy, &first, &second, &encode, &late};
    const auto [learning, statements] =
        learn_logged(con,
                     "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE, 'oslo', 1.0::DOUBLE), "
                     "(3.0, 50.0, 'rome', 3.0)) t(a, b, city, x)",
                     steps);
    CHECK(statements == 3);
    const std::array<int, 5> runs{0, 1, 1, 1, 2};
    for (std::size_t at = 0; at < runs.size(); ++at) {
        INFO("step " << at);
        CHECK(learning.runs.steps.at(at).learn_run == runs.at(at));
    }
    // b is '20.0' and '100.0' once branchy applies; city is gone by then.
    for (const std::size_t at : {1U, 2U}) {
        INFO("step " << at);
        REQUIRE(learning.values.at(at).size() == 2);
        CHECK(learned_value(learning.values.at(at), "b", "low") == duckdb::Value("100.0"));
        CHECK(learned_value(learning.values.at(at), "city", "low") == duckdb::Value("oslo"));
    }
}

TEST_CASE("a step whose learned column a later dynamic step takes away is refused once every "
          "step before it applies",
          "[compose][runs]") {
    // k learns x in run 0, picky reading nothing yet; in run 1 picky reads x
    // and takes it away, so k is not applied there; in run 2 x is gone.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Picky picky;
    const Learner k("k", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&encode, &picky, &k};
    const Input input = sq::compose::input(con, cities);
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("the chain learned");
    } catch (const sq::core::StepError &error) {
        CHECK(error.position() == 3);
        CHECK(std::string(error.what()) ==
              "k (step 3) reads the column 'x', which does not reach it.");
    }
}

TEST_CASE("a step not applied whose columns cannot be known stops every later step learning "
          "in the run",
          "[compose][runs]") {
    // typed's x + 1 is of a type the planner does not know, so it plans
    // picky over no x; in run 0 x reaches picky before the encoder applies,
    // and picky raises: what it changes is not known, so last, on x * 10
    // alone, learns in run 1.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Typed typed;
    const Picky picky(true);
    const Learner last("last", {{"mean", mean_of}}, std::vector<std::string>{"y"});
    const std::vector<const sq::step::Step *> steps{&encode, &typed, &picky, &last};
    const auto [learning, statements] =
        learn_logged(con, "SELECT city, x, x * 10 AS y FROM (" + std::string(cities) + ")", steps);
    CHECK(learning.runs.steps.at(3).learn_run == 1);
    CHECK(learned_value(learning.values.at(3), "y", "mean") == duckdb::Value::DOUBLE(40.0));
}

TEST_CASE("a user's step declared static needing its values as values raises its own error",
          "[compose][runs]") {
    // typed's output is of a type the planner does not know, so branchy's
    // failure on references is not refused when planned: it is raised when
    // the run applies it, or, last, when its answer is checked.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, branching);
    const Typed typed;
    const Branchy branchy({"x"}, Kind::stable, 1e9, Branchy::On::doubles, "x");
    const Learner after("after", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const auto raised = [&](std::span<const sq::step::Step *const> steps) {
        Inspections memory;
        try {
            (void)sq::compose::learn_chain(con, input, steps, memory);
        } catch (const sq::core::StepError &error) {
            CHECK(error.position() == 2);
            return error.message();
        }
        return std::string("learned");
    };
    const std::vector<const sq::step::Step *> applied{&typed, &branchy, &after};
    CHECK(raised(applied) == "branchy needs this mean. Why: it writes it in. Fix: learn it first.");
    const std::vector<const sq::step::Step *> last{&typed, &branchy};
    CHECK(raised(last) == "branchy needs this mean. Why: it writes it in. Fix: learn it first.");
}

TEST_CASE("a stop asked for between two runs stops the next before it runs", "[compose][runs]") {
    // The stopper learns beside the encoder in run 0; run 1 applies it from
    // its values, and it asks for a stop there, before run 1's statement.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Stopper stopper;
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> steps{&encode, &stopper, &centre};
    const Input input = sq::compose::input(con, cities);
    Inspections memory;
    sq::compose::watch_runs(true);
    CHECK_THROWS_AS(sq::compose::learn_chain(con, input, steps, memory),
                    duckdb::InterruptException);
    sq::compose::watch_runs(false);
}

TEST_CASE("a step learning nothing after a dynamic step not applied reads what it passes on",
          "[compose][runs]") {
    // The encoder is not applied in run 0, and city is gone for the steps
    // after it: typed, reading every column, adds 1 to x and y alone.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Typed typed(std::vector<std::string>{});
    const Learner last("last", {{"mean", mean_of}}, std::vector<std::string>{"y"});
    const std::vector<const sq::step::Step *> steps{&encode, &typed, &last};
    const auto [learning, statements] =
        learn_logged(con, "SELECT city, x, x * 10 AS y FROM (" + std::string(cities) + ")", steps);
    // y + 1: 11, 21, 41, 91.
    CHECK(learned_value(learning.values.at(2), "y", "mean") == duckdb::Value::DOUBLE(41.0));
}

TEST_CASE("an undeclared step raising on its real values learns again as dynamic, raising when "
          "applied with them",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Branchy branchy({"x"}, std::nullopt, 2.5, Branchy::On::raises);
    const Learner after("after", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&branchy, &after};
    CHECK(refused(con, branching, steps) == "branchy refuses its mean.\nit is the branch.\n"
                                            "learn another.");
    // Its check's call, then the call of the run applying it after it learned
    // again: never raised at the check.
    const auto calls = calls_of(branchy);
    REQUIRE(calls.size() >= 3);
    CHECK(std::vector<std::string>(calls.end() - 3, calls.end()) ==
          std::vector<std::string>{"x ref", "x 2.5", "x 2.5"});
}

TEST_CASE("a step learning nothing that cannot apply past a step not applied holds back the "
          "steps reading what it changes",
          "[compose][runs]") {
    // typed, inspected static where b is a DOUBLE and remembered so, raises
    // on a DECIMAL. branchy, inspected static, needs b's mean itself, so it
    // is not applied in run 0 and b stays a DECIMAL there: typed is not
    // applied either, and last, on y, which typed changes, waits for run 1,
    // where branchy makes b text.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Branchy branchy({"a", "b"}, std::nullopt, 20.0, Branchy::On::text, "b", true);
    const Typed typed({"b", "y"}, true);
    const Learner last("last", {{"mean", mean_of}}, std::vector<std::string>{"y"});
    Inspections memory;
    const std::vector<const sq::step::Step *> first{&typed, &last};
    const Input wide = sq::compose::input(
        con, "SELECT * FROM (VALUES (10.0::DOUBLE, 100.0::DOUBLE), (30.0, 300.0)) t(b, y)");
    (void)sq::compose::learn_chain(con, wide, first, memory);
    const std::vector<const sq::step::Step *> steps{&branchy, &typed, &last};
    const Input decimals = sq::compose::input(
        con, "SELECT * FROM (VALUES (1.0, 10.0, 100.0::DOUBLE), (3.0, 30.0, 300.0)) t(a, b, y)");
    const auto learning = sq::compose::learn_chain(con, decimals, steps, memory);
    CHECK(learning.runs.steps.at(2).learn_run == 1);
    CHECK(learned_value(learning.values.at(2), "y", "mean") == duckdb::Value::DOUBLE(201.0));
}

TEST_CASE("a user's step declared static, last, keeps an answer for each column it read",
          "[compose][runs]") {
    // Nothing in the run reads it, so the run made no answer: each column's
    // answer to its real values is asked and kept, y's though it learned
    // nothing.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Range range({"x", "y"}, true, Kind::stable, "y");
    const std::vector<const sq::step::Step *> steps{&range};
    const Input input = sq::compose::input(con, branching);
    Inspections memory;
    const auto learning = sq::compose::learn_chain(con, input, steps, memory);
    REQUIRE(learning.answers.size() == 1);
    REQUIRE(learning.answers.front().size() == 2);
    CHECK(learning.answers.front().at(0).first == "x");
    CHECK(learning.answers.front().at(1).first == "y");
    CHECK(learning.kinds == std::vector<std::optional<Kind>>{Kind::stable});
}

TEST_CASE("a stage reading the data inside a union is a level deeper than the data",
          "[compose][runs][depth]") {
    // The modes of x and y are learned in one stage, a union of one branch
    // each, every branch reading the input three subqueries deep: source 1,
    // the modes' stage 5, l01 (source and the modes' stage) 7, and DuckDB's
    // two levels beyond: 9.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(
        con, "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE), (2.0, 20.0)) t(x, y)");
    Inspections memory;
    const Learner modes("modes", {{"mode", [](const Field &x) {
                                       return agg_of("mode", sq::expr::column(x.name));
                                   }}});
    const std::vector<const sq::step::Step *> steps{&modes};
    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    CHECK(sq::compose::depth_of(*statement) == 9);
}

TEST_CASE("a step after a dynamic step not applied reads only the columns it passes on",
          "[compose][runs]") {
    // The encoder takes city away once applied, so in run 0 text, reading the
    // text columns, reads none: city is not among them.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Lowest text("text");
    const std::vector<const sq::step::Step *> steps{&encode, &text};
    const Input input = sq::compose::input(con, cities);
    Inspections memory;
    const auto learning = sq::compose::learn_chain(con, input, steps, memory);
    CHECK(learning.values.at(1).empty());
}

TEST_CASE("the walk of a run stops at the first step that reads other columns once it applies",
          "[compose][runs]") {
    // first keeps each text column and adds <column>_low beside it; k reads
    // city_low. In run 1 first reads b too, now text, so it and k learn
    // again: k is never asked for city_low before first applies.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Branchy branchy({"a", "b"}, std::nullopt, 30.0, Branchy::On::text, "b", true);
    const Lowest first("first", true);
    const Learner k(
        "k", {{"low", [](const Field &x) { return unary("min", sq::expr::column(x.name)); }}},
        std::vector<std::string>{"city_low"});
    const std::vector<const sq::step::Step *> steps{&branchy, &first, &k};
    const auto [learning, statements] = learn_logged(
        con,
        "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE, 'oslo'), (3.0, 50.0, 'rome')) "
        "t(a, b, city)",
        steps);
    CHECK(learning.runs.steps.at(1).learn_run == 1);
    CHECK(learning.runs.steps.at(2).learn_run == 1);
    CHECK(learned_value(learning.values.at(2), "city_low", "low") == duckdb::Value("oslo"));
}

TEST_CASE("a step learning nothing whose columns cannot be known past a step not applied is "
          "not applied",
          "[compose][runs]") {
    // As picky's raise, for a step that learns nothing: in run 0 it is not
    // applied and what it changes is not known, so last waits for run 1.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Typed typed;
    const Picky picky(true, false);
    const Learner last("last", {{"mean", mean_of}}, std::vector<std::string>{"y"});
    const std::vector<const sq::step::Step *> steps{&encode, &typed, &picky, &last};
    const auto [learning, statements] =
        learn_logged(con, "SELECT city, x, x * 10 AS y FROM (" + std::string(cities) + ")", steps);
    CHECK(learning.runs.steps.at(3).learn_run == 1);
    CHECK(learned_value(learning.values.at(3), "y", "mean") == duckdb::Value::DOUBLE(40.0));
}

TEST_CASE("a step whose column a dynamic step learning in the run takes away waits for it",
          "[compose][runs]") {
    // picky raises in run 0, so k waits; in run 1 picky reads x and takes it
    // away, so k waits again, and in run 2, x gone, it is refused.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Typed typed;
    const Picky picky(true);
    const Learner k("k", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&encode, &typed, &picky, &k};
    const Input input = sq::compose::input(con, cities);
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("the chain learned");
    } catch (const sq::core::StepError &error) {
        CHECK(error.position() == 4);
        CHECK(std::string(error.what()) ==
              "k (step 4) reads the column 'x', which does not reach it.");
    }
}

TEST_CASE("a step reading a column that never reaches it waits past a step not applied, then "
          "is refused",
          "[compose][runs]") {
    // odd is not applied in run 0, so k, reading gone, waits rather than learn
    // a column that is not there; in run 1, every step before it applied, it
    // is refused, naming the column.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Odd odd(std::vector<std::string>{"a", "b"});
    const Learner k("k", {{"mean", mean_of}}, std::vector<std::string>{"gone"});
    const std::vector<const sq::step::Step *> steps{&odd, &k};
    const Input input =
        sq::compose::input(con, "SELECT * FROM (VALUES (1.0, 10.0), (3.0, 30.0)) t(a, b)");
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("the chain learned");
    } catch (const sq::core::StepError &error) {
        CHECK(error.position() == 2);
        CHECK(std::string(error.what()) ==
              "k (step 2) reads the column 'gone', which does not reach it.");
    }
}

TEST_CASE("a sort's stage reading the data inside a union is a level deeper than the data",
          "[compose][runs][depth]") {
    // The medians of x and y share one sort: its values stage, a union of a
    // branch each reading the input one subquery deep, 3; the tally 4; the
    // counts 5; the quantiles, reading the values four subqueries deep (7)
    // and the counts three (8), 9; l01, joining the input and the
    // quantiles, 11; and DuckDB's two levels beyond: 13.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(
        con, "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE), (2.0, 20.0)) t(x, y)");
    Inspections memory;
    const Learner medians("medians", {{"median", median_of}});
    const std::vector<const sq::step::Step *> steps{&medians};
    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    CHECK(sq::compose::depth_of(*statement) == 13);
}

TEST_CASE("a stage of a kind of query sqlearn never builds is its own bug when counted",
          "[compose][runs][depth]") {
    // A recursive stage: its depth cannot be counted, so it is refused as
    // sqlearn's bug rather than counted short.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    auto statements = con.ExtractStatements(
        "WITH RECURSIVE s AS (SELECT 1 AS n), "
        "r AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM r WHERE n < 3) SELECT * FROM r");
    REQUIRE(statements.size() == 1);
    const auto &statement = statements.front()->Cast<duckdb::SelectStatement>();
    CHECK_THROWS_AS(sq::compose::depth_of(statement), sq::core::Error);
}

TEST_CASE("a step after one whose learned column is taken away is not checked before it",
          "[compose][runs]") {
    // k learns x in run 0; in run 1 picky takes x away, and lowest, last,
    // learns over relabel's text output, so the run walks past k: k, not
    // applied there, leaves every step after it unapplied, so typed,
    // learning nothing and reading x, is not refused for x before k is, in
    // run 2.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Picky picky;
    const Learner k("k", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const Typed typed;
    const Relabel relabel("w");
    const Lowest lowest("lowest");
    const std::vector<const sq::step::Step *> steps{&encode, &picky, &k, &typed, &relabel, &lowest};
    const Input input =
        sq::compose::input(con, "SELECT city, x, city AS w FROM (" + std::string(cities) + ")");
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("the chain learned");
    } catch (const sq::core::StepError &error) {
        CHECK(error.position() == 3);
        CHECK(std::string(error.what()) ==
              "k (step 3) reads the column 'x', which does not reach it.");
    }
}

namespace {

/// A step learning each column's median, its interquartile range and its
/// mode (a sort and a mode's stage), applying the column less its median.
std::unique_ptr<Learner> sorting() {
    return std::make_unique<Learner>(
        "sorting",
        Builders{
            {"median", median_of},
            {"iqr", [](const Field &x) { return agg_of("iqr", sq::expr::column(x.name)); }},
            {"mode", [](const Field &x) { return agg_of("mode", sq::expr::column(x.name)); }}});
}

/// The data a chain of `sorting` steps reads: two numbers.
constexpr std::string_view sortable =
    "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE), (2.0, 20.0), (5.0, 7.0)) t(x, y)";

/// The stack a chain took, at each of several depths.
struct Taken {
    std::vector<std::pair<std::size_t, std::size_t>> at; ///< depth, bytes
    /// @return The bytes a level between the measurements `from` and the
    ///     next, signed so a measurement that shrinks prints as it is.
    [[nodiscard]] std::int64_t per_level(std::size_t from) const {
        const auto &low = at.at(from);
        const auto &high = at.at(from + 1);
        return (static_cast<std::int64_t>(high.second) - static_cast<std::int64_t>(low.second)) /
               (static_cast<std::int64_t>(high.first) - static_cast<std::int64_t>(low.first));
    }
    /// @return What the longest measurement leaves past the last slope.
    [[nodiscard]] std::int64_t fixed() const {
        const auto &last = at.back();
        return static_cast<std::int64_t>(last.second) -
               (per_level(at.size() - 2) * static_cast<std::int64_t>(last.first));
    }
    /// @return Each measurement and each slope, as a line.
    [[nodiscard]] std::string text() const {
        std::string out;
        for (const auto &[depth, bytes] : at) {
            out += std::format("{} bytes at depth {}; ", bytes, depth);
        }
        for (std::size_t from = 0; from + 1 < at.size(); ++from) {
            out += std::format("{} a level ({} to {}); ", per_level(from), at.at(from).first,
                               at.at(from + 1).first);
        }
        return out + std::format("{} fixed at the longest", fixed());
    }
};

} // namespace

TEST_CASE("the stack a chain of sorting steps takes is under the bound, and printed",
          "[compose][runs][depth]") {
    // The facts the stack bound rests on (#132), for chains whose stages
    // nest subqueries (a sort, a mode): the deepest a thread of a 64 MiB
    // stack goes learning such a chain and reading its applied rows, against
    // the depth `depth_of` counts. Each is under stack_reserve plus
    // stack_per_level a level, the bound's own claim, so a chain the bound
    // lets a thread take never overflows it.
#if defined(SQ_TEST_DUCKDB_SANITIZED_ALONE)
    // Mull's build: DuckDB sanitized, our objects not, so the constants,
    // which follow our objects' build, do not describe DuckDB's frames.
    SKIP("DuckDB's frames are not those the stack's constants follow here");
#endif
    const auto bound = [](std::size_t depth) {
        return sq::compose::stack_reserve + (depth * sq::compose::stack_per_level);
    };
    const auto made = [](std::size_t count) {
        std::vector<std::unique_ptr<Learner>> out;
        out.reserve(count);
        for (std::size_t at = 0; at < count; ++at) {
            out.push_back(sorting());
        }
        return out;
    };
    const auto chain = [](const std::vector<std::unique_ptr<Learner>> &learners) {
        std::vector<const sq::step::Step *> steps;
        steps.reserve(learners.size());
        for (const auto &one : learners) {
            steps.push_back(one.get());
        }
        return steps;
    };
    const auto learned = [&](std::size_t count) {
        duckdb::DuckDB db(nullptr);
        duckdb::Connection con(db);
        const Input input = sq::compose::input(con, sortable);
        const auto learners = made(count);
        const auto steps = chain(learners);
        Inspections memory;
        std::size_t depth = 0;
        const auto used = sq::memory::deepest_on_a_stack(std::size_t{64} << 20U, [&] {
            const auto statement = sq::compose::learn_statement(con, input, steps, memory);
            REQUIRE(statement);
            depth = sq::compose::depth_of(*statement);
            (void)sq::compose::learn_chain(con, input, steps, memory);
        });
        return std::pair{depth, used.value_or(0)};
    };
    const auto read = [&](std::size_t count) {
        duckdb::DuckDB db(nullptr);
        duckdb::Connection con(db);
        const Input input = sq::compose::input(con, sortable);
        const auto learners = made(count);
        const auto steps = chain(learners);
        const std::vector<Values> values(
            count, Values{{.column = "x", .values = {{"median", duckdb::Value::DOUBLE(1.0)}}},
                          {.column = "y", .values = {{"median", duckdb::Value::DOUBLE(1.0)}}}});
        std::size_t depth = 0;
        const auto used = sq::memory::deepest_on_a_stack(std::size_t{64} << 20U, [&] {
            const auto statement = sq::compose::apply_chain(con, input, steps, values);
            depth = sq::compose::depth_of(*statement);
            const auto result = con.Query(sq::compose::apply_sql(*statement, con));
            REQUIRE_FALSE(result->HasError());
        });
        return std::pair{depth, used.value_or(0)};
    };
    // At three depths or more: DuckDB's fixed costs grow and then saturate
    // (compose.hpp), so the slope between the longest two is the levels'
    // own; the bound is checked on every total, never on a slope.
    Taken learning;
    for (const std::size_t count : {8U, 16U, 24U}) {
        learning.at.push_back(learned(count));
    }
    Taken reading;
    for (const std::size_t count : {100U, 200U, 300U}) {
        reading.at.push_back(read(count));
    }
    WARN("[stack] learn of sorting steps: " << learning.text());
    WARN("[stack] read of sorting steps' rows: " << reading.text());
    for (const Taken *one : {&learning, &reading}) {
        CHECK(one->at.back().second > one->at.front().second);
        for (const auto &[depth, bytes] : one->at) {
            INFO("depth " << depth);
            CHECK(bytes <= bound(depth));
        }
    }
}

namespace {

/// A user's step declared static learning each column's mean and applying
/// a column the data does not hold, `nope`: SQL DuckDB refuses to bind.
class Nope final : public sq::step::Step {
public:
    [[nodiscard]] std::string name() const override { return "nope"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {"x"};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "mean", .aggregate = mean_of(x)});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)x;
        (void)learned;
        return sq::expr::column("nope");
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        return sq::select::Selector::cols({"x"});
    }

    [[nodiscard]] bool built_in() const override { return false; }
};

} // namespace

namespace {

/// A user's step declared static learning x's mean and applying the
/// expression it is given, parsed.
class Expressed final : public sq::step::Step {
public:
    explicit Expressed(std::string sql) : sql_(std::move(sql)) {}

    [[nodiscard]] std::string name() const override { return "expressed"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {"x"};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "mean", .aggregate = mean_of(x)});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)x;
        (void)learned;
        return sq::expr::parse(sql_);
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override {
        return sq::select::Selector::cols({"x"});
    }

    [[nodiscard]] bool built_in() const override { return false; }

private:
    std::string sql_;
};

} // namespace

TEST_CASE("a lambda's parameter is a level deeper than its place, a column outside it is not",
          "[compose][runs][depth]") {
    // DuckDB binds a reference to a lambda's parameter again as the
    // parameter's: `1 + e` in the body takes a level more than `1 + x`, x a
    // column of the data. Each refused at its count, and bound by DuckDB
    // one level past it, as DuckDB counts it.
    const auto learned = [](const std::string &sql, std::size_t limit) {
        duckdb::DuckDB db(nullptr);
        duckdb::Connection con(db);
        REQUIRE_FALSE(con.Query("SET max_expression_depth = " + std::to_string(limit))->HasError());
        const Expressed step(sql);
        const std::vector<const sq::step::Step *> steps{&step};
        const Input input = sq::compose::input(con, sortable);
        const std::vector<Values> values{
            Values{{.column = "x", .values = {{"mean", duckdb::Value::DOUBLE(1.0)}}}}};
        try {
            const auto statement = sq::compose::apply_chain(con, input, steps, values);
            (void)con.context->BindStatement(statement->Copy());
        } catch (const sq::core::StepError &error) {
            return error.why();
        }
        return std::string("bound");
    };
    // No macro (list_sum is one: DuckDB binds its expansion, deeper than
    // sqlearn counts, which the net names the setting for).
    const std::string outside = "list_transform([1.0], lambda e: 1 + (1 + (1 + (1 + (1 + x)))))";
    const std::string parameter = "list_transform([1.0], lambda e: 1 + (1 + (1 + (1 + (1 + e)))))";
    const auto takes = [](std::size_t levels) {
        return "DuckDB counts the levels of each expression a stage holds against "
               "max_expression_depth, from 5 of its own: one of this step's takes " +
               std::to_string(levels) + " levels.";
    };
    CHECK(learned(outside, 11) == takes(12));
    CHECK(learned(outside, 12) == takes(12));
    CHECK(learned(outside, 13) == "bound");
    CHECK(learned(parameter, 13) == takes(13));
    CHECK(learned(parameter, 14) == "bound");
}

TEST_CASE("a macro DuckDB refuses at a lowered setting is the setting's on a small stack, never a "
          "crash",
          "[compose][runs][depth]") {
    // deep(x) expands to x + 1 nested 900 deep, which sqlearn's count never
    // sees: DuckDB refuses it at 20 on the caller's small stack, and binding
    // it again at DuckDB's default takes more stack than that thread has
    // (about 1 MB on macOS), so it is bound again on a thread of its own: the
    // setting's refusal, never a crash.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    std::string body = "x";
    for (int at = 0; at < 450; ++at) {
        body.insert(0, "(");
        body += " + 1)";
    }
    REQUIRE_FALSE(con.Query("CREATE MACRO deep1(x) AS " + body)->HasError());
    REQUIRE_FALSE(con.Query("CREATE MACRO deep(x) AS deep1(deep1(x))")->HasError());
    REQUIRE_FALSE(con.Query("SET max_expression_depth = 20")->HasError());
    const Expressed first("deep(x)");
    const Expressed second("deep(x)");
    const std::vector<const sq::step::Step *> steps{&first, &second};
    const Input input = sq::compose::input(con, sortable);
    const std::vector<Values> values(
        2, Values{{.column = "x", .values = {{"mean", duckdb::Value::DOUBLE(1.0)}}}});
    std::string refused;
    // A thread of the reserve and half a MiB: 1 MiB in release, as a
    // program's main thread on Windows.
    const auto reached =
        sq::memory::deepest_on_a_stack(sq::compose::stack_reserve + (std::size_t{512} << 10U), [&] {
            try {
                (void)sq::compose::apply_chain(con, input, steps, values);
            } catch (const sq::core::UserError &error) {
                refused = error.message();
            }
        });
    REQUIRE(reached.has_value());
    CHECK(refused.starts_with(
        "DuckDB refused the statement the steps build while binding or planning it. Why: "
        "max_expression_depth is 20, lowered from DuckDB's default 1000, and the chain needs "
        "more levels: it binds at the default."));
}

TEST_CASE("an expression deeper than max_expression_depth is refused naming the setting",
          "[compose][runs][depth]") {
    // A chain of three sorting steps at a lowered max_expression_depth: the
    // first step's quantiles hold an expression 20 levels deep as DuckDB's
    // expression binder counts it (a lambda's body one level below the
    // function holding it), so it is refused at step 1, naming the setting,
    // never as sqlearn's bug; at 21 one sorting step learns.
    for (const std::size_t limit : {14U, 17U, 20U}) {
        INFO("max_expression_depth " << limit);
        duckdb::DuckDB db(nullptr);
        duckdb::Connection con(db);
        REQUIRE_FALSE(con.Query("SET max_expression_depth = " + std::to_string(limit))->HasError());
        std::vector<std::unique_ptr<Learner>> made;
        std::vector<const sq::step::Step *> steps;
        for (std::size_t at = 0; at < 3; ++at) {
            made.push_back(sorting());
            steps.push_back(made.back().get());
        }
        const Input input = sq::compose::input(con, sortable);
        Inspections memory;
        try {
            (void)sq::compose::learn_chain(con, input, steps, memory);
            FAIL("the chain learned");
        } catch (const sq::core::StepError &error) {
            CHECK(error.position() == 1);
            CHECK(error.message() ==
                  "sorting (step 1) writes an expression deeper than DuckDB's "
                  "max_expression_depth, " +
                      std::to_string(limit) +
                      " levels. Why: DuckDB counts the levels of each expression a stage holds "
                      "against max_expression_depth, from 5 of its own: one of this step's takes "
                      "20 levels. Fix: run the chain on a connection with a larger limit, passed "
                      "to sq.set_config(connection=...) after SET max_expression_depth = 40.");
        }
    }
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query("SET max_expression_depth = 21")->HasError());
    const auto one = sorting();
    const std::vector<const sq::step::Step *> steps{one.get()};
    const Input input = sq::compose::input(con, sortable);
    Inspections memory;
    CHECK_NOTHROW((void)sq::compose::learn_chain(con, input, steps, memory));
}

TEST_CASE("SQL DuckDB refuses to bind at any max_expression_depth is the step's own",
          "[compose][runs][depth]") {
    // nope's SQL never binds, at DuckDB's default or at a lowered
    // max_expression_depth: the step's to fix at both, named at its
    // position, never the setting's.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Nope nope;
    const Learner after("after", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&nope, &after};
    const Input input = sq::compose::input(con, branching);
    Inspections memory;
    for (const char *const limit : {"1000", "500"}) {
        INFO("max_expression_depth " << limit);
        REQUIRE_FALSE(con.Query("SET max_expression_depth = " + std::string(limit))->HasError());
        try {
            (void)sq::compose::learn_chain(con, input, steps, memory);
            FAIL("the chain learned");
        } catch (const sq::core::StepError &error) {
            CHECK(error.position() == 1);
            CHECK(std::string(error.what()) ==
                  "nope (step 1) reads column 'nope', which is not in the data reaching it.");
        }
    }
}

TEST_CASE("an expression's levels follow DuckDB's count at its edge", "[compose][runs][depth]") {
    // A mode of x is learned in a stage whose deepest expression, inside its
    // subqueries, takes 10 levels: refused at 10, learned at 11, as DuckDB
    // counts it. A stage of columns alone takes 6: applied at 7.
    const auto learned = [](std::size_t limit) {
        duckdb::DuckDB db(nullptr);
        duckdb::Connection con(db);
        REQUIRE_FALSE(con.Query("CREATE TABLE t AS " + std::string(sortable))->HasError());
        REQUIRE_FALSE(con.Query("SET max_expression_depth = " + std::to_string(limit))->HasError());
        const Learner mode(
            "mode",
            {{"mode", [](const Field &x) { return agg_of("mode", sq::expr::column(x.name)); }}},
            std::vector<std::string>{"x"});
        const std::vector<const sq::step::Step *> steps{&mode};
        const Input input = sq::compose::input(con, "SELECT * FROM t");
        Inspections memory;
        try {
            (void)sq::compose::learn_chain(con, input, steps, memory);
        } catch (const sq::core::StepError &error) {
            return error.message();
        }
        return std::string("learned");
    };
    CHECK(learned(10) ==
          "mode (step 1) writes an expression deeper than DuckDB's max_expression_depth, 10 "
          "levels. Why: DuckDB counts the levels of each expression a stage holds against "
          "max_expression_depth, from 5 of its own: one of this step's takes 10 levels. Fix: run "
          "the chain on a connection with a larger limit, passed to "
          "sq.set_config(connection=...) after SET max_expression_depth = 20.");
    CHECK(learned(11) == "learned");

    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query("CREATE TABLE t AS " + std::string(sortable))->HasError());
    REQUIRE_FALSE(con.Query("SET max_expression_depth = 7")->HasError());
    const Input input = sq::compose::input(con, "SELECT * FROM t");
    // lowest reads the text columns, of which t has none: its stage passes
    // x and y on, each a column alone.
    const Lowest lowest("lowest");
    const std::vector<const sq::step::Step *> steps{&lowest};
    const std::vector<Values> values(1);
    const auto statement = sq::compose::apply_chain(con, input, steps, values);
    REQUIRE(statement);
}

TEST_CASE("DuckDB's planner refusing a tree too deep at a lowered setting is the setting's",
          "[compose][runs][depth]") {
    // The modes of x and y, a union, at max_expression_depth 11: DuckDB's
    // logical planner, which counts its operators, refuses the tree, past
    // sqlearn's own count; bound again at DuckDB's default it binds, so the
    // refusal names the setting.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query("CREATE TABLE t AS " + std::string(sortable))->HasError());
    REQUIRE_FALSE(con.Query("SET max_expression_depth = 11")->HasError());
    const Learner modes("modes", {{"mode", [](const Field &x) {
                                       return agg_of("mode", sq::expr::column(x.name));
                                   }}});
    const std::vector<const sq::step::Step *> steps{&modes};
    const Input input = sq::compose::input(con, "SELECT * FROM t");
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("the chain learned");
    } catch (const sq::core::StepError &error) {
        FAIL("a step was blamed: " << error.message());
    } catch (const sq::core::UserError &error) {
        CHECK(error.message().starts_with(
            "DuckDB refused the statement the steps build while binding or planning it. Why: "
            "max_expression_depth is 11, lowered from DuckDB's default 1000, and the chain "
            "needs more levels: it binds at the default. DuckDB says: Parser Error: "));
    }
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
