/// @file
/// The 32 distribution functions, sqlearn_<family>_<kind>, built from one
/// table: each family's parameters after x (or p), each of the eight kinds,
/// each name in two overloads chosen by its value argument (x, or p): DOUBLE
/// gives DOUBLE, FLOAT gives FLOAT; the parameters DOUBLE in both (DuckDB
/// casts any numeric type to them), and an integer or DECIMAL value binds to
/// DOUBLE, its implicit cast costing 104 there against 110 to FLOAT in the
/// pinned DuckDB (src/function/cast_rules.cpp). The FLOAT overload answers
/// the float64 function at the same value, rounded to float: until the
/// benchmark shows a float32 kernel faster, that rounding serves it (ADR
/// 0087; dist/f32's kernels are reached from the tests and the benchmark
/// alone). DuckDB's executor reads the vectors, flat, constant or dictionary
/// alike, and gives NULL for a row with a NULL argument without calling the
/// body; every other row is answered by the dist group, which knows no
/// DuckDB. A NaN argument is refused by default and answered with NaN under
/// `SET sqlearn_nan = 'propagate'` (the group itself keeps NaN in, NaN out;
/// the setting is read here, a chunk at a time). A refusal (sqlearn's error, its message beginning
/// with the function's name) stops the query as DuckDB's InvalidInputException; an error Boost.Math
/// still reports reaches the user as DuckDB's internal error through the guard, never a crash
/// (guard.hpp). Every argument a constant is answered once, as a constant, by the executor itself
/// (docs/specs/native-engine-phase-3b.md §4.1 to §4.3).
#include "dist_functions.hpp"

#include "guard.hpp"

#include "core/error.hpp"

#include "dist/dist.hpp"

// The executors' vector types and GetTypeId, which their templates
// instantiate: include-what-you-use counts them used, misc-include-cleaner
// does not.
#include "duckdb/common/enums/set_scope.hpp"
#include "duckdb/common/enums/vector_type.hpp" // IWYU pragma: keep
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/type_util.hpp" // IWYU pragma: keep
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/types/vector.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/common/vector_operations/binary_executor.hpp"
#include "duckdb/common/vector_operations/ternary_executor.hpp"
#include "duckdb/execution/expression_executor_state.hpp"
#include "duckdb/function/function.hpp"
#include "duckdb/function/function_set.hpp"
#include "duckdb/function/scalar_function.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/config.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/extension/extension_loader.hpp"
#include "duckdb/main/setting_info.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <format>
#include <source_location>
#include <span>
#include <string>
#include <string_view>
#include <utility>

namespace sq::extension {

namespace {

using dist::Family;
using dist::Kind;

/// The eight kinds, in the order the functions are registered.
constexpr std::array kinds = {Kind::pdf, Kind::logpdf, Kind::cdf, Kind::logcdf,
                              Kind::sf,  Kind::logsf,  Kind::ppf, Kind::isf};

/// A family and the SQL names of its parameters after x (or p).
struct Shape {
    /// The distribution.
    Family family;
    /// Its parameters' names, in the SQL function's order.
    std::span<const std::string_view> parameters;
};

constexpr std::array<std::string_view, 2> norm_parameters = {"mean", "sd"};
constexpr std::array<std::string_view, 1> df_parameters = {"df"};
constexpr std::array<std::string_view, 2> f_parameters = {"dfn", "dfd"};

/// The four families, each with its parameters: the table the 32 are built
/// from.
constexpr std::array shapes = {
    Shape{.family = Family::norm, .parameters = norm_parameters},
    Shape{.family = Family::t, .parameters = df_parameters},
    Shape{.family = Family::chi2, .parameters = df_parameters},
    Shape{.family = Family::f, .parameters = f_parameters},
};

/// The name of the setting that decides what a NaN argument does.
constexpr std::string_view nan_setting = "sqlearn_nan";
/// The setting's two values.
constexpr std::string_view refuse_nan = "refuse";
constexpr std::string_view propagate_nan = "propagate";

/// Return `text` in lower case (ASCII), as the setting's values are read in
/// any case.
/// @param text The value given.
/// @return It in lower case.
std::string lowered(std::string text) {
    // ASCII alone, as the two values are: no locale enters.
    std::ranges::transform(text, text.begin(), [](char c) {
        return c >= 'A' && c <= 'Z' ? static_cast<char>(c - 'A' + 'a') : c;
    });
    return text;
}

/// Return whether this query's NaN arguments are answered with NaN
/// (`sqlearn_nan` = 'propagate') and not refused (the default). It is read
/// once a chunk, from the client's own settings, and a query's settings do
/// not change while it runs.
/// @param state The executor's state, which knows the client's context.
/// @return True under 'propagate'; false under 'refuse', unset, or when the
/// executor has no client context.
bool propagates_nan(duckdb::ExpressionState &state) {
    if (!state.HasContext()) {
        return false;
    }
    duckdb::Value value;
    if (!state.GetContext().TryGetCurrentSetting(duckdb::Identifier(std::string(nan_setting)),
                                                 value)) {
        return false;
    }
    return lowered(value.ToString()) == propagate_nan;
}

/// Refuse a NaN argument, in sqlearn's form (the group's own primitive keeps
/// NaN in, NaN out; the setting decides here).
/// @param name The SQL function's name, which the message begins with.
/// @param argument The argument's SQL name.
/// @throws sq::core::Error always.
[[noreturn]] void nan_refused(const std::string &name, std::string_view argument) {
    throw core::Error(
        std::format("{}: {} is NaN", name, argument),
        "a NaN has no probability; it usually means a constant column or a bug upstream",
        std::format("filter it with WHERE NOT isnan({}), or SET {} = '{}' to get NaN back",
                    argument, nan_setting, propagate_nan));
}

/// Refuse `value` when it is NaN and NaN is not propagated.
/// @param propagate Whether NaN is answered with NaN.
/// @param name The SQL function's name.
/// @param argument The argument's SQL name.
/// @param value The argument's value on this row.
void check_nan(bool propagate, const std::string &name, std::string_view argument, double value) {
    if (!propagate && std::isnan(value)) {
        nan_refused(name, argument);
    }
}

/// The SQL names of a function's arguments, in order: x (or p) then the
/// family's parameters.
using Names = std::array<std::string_view, 3>;

/// Answer a one-parameter family's `kind` over a chunk: x (or p) and its
/// parameter.
/// @tparam Value The value argument's and the answer's type: double, or float
/// (the float64 function's answer rounded to it).
/// @tparam Answer The dist group's function: t or chi2.
/// @param name The SQL function's name, for the guard's message.
/// @param names Its arguments' SQL names.
/// @param kind What it gives.
/// @param state The executor's state: the client's settings.
/// @param args The chunk: x (or p), then the parameter.
/// @param result The answers, NULL where an argument is NULL.
template <class Value, double (*Answer)(Kind, double, double)>
void two(const std::string &name, const Names &names, Kind kind, duckdb::ExpressionState &state,
         duckdb::DataChunk &args, duckdb::Vector &result) {
    refusing(name, [&] {
        const bool propagate = propagates_nan(state);
        duckdb::BinaryExecutor::Execute<Value, double, Value>(
            args.data.at(0), args.data.at(1), result, [&](Value x, double parameter) {
                const auto value = static_cast<double>(x);
                check_nan(propagate, name, names.at(0), value);
                check_nan(propagate, name, names.at(1), parameter);
                return static_cast<Value>(Answer(kind, value, parameter));
            });
    });
}

/// Answer a two-parameter family's `kind` over a chunk: x (or p) and its two
/// parameters.
/// @tparam Value The value argument's and the answer's type: double, or float
/// (the float64 function's answer rounded to it).
/// @tparam Answer The dist group's function: norm or f.
/// @param name The SQL function's name, for the guard's message.
/// @param names Its arguments' SQL names.
/// @param kind What it gives.
/// @param state The executor's state: the client's settings.
/// @param args The chunk: x (or p), then the two parameters.
/// @param result The answers, NULL where an argument is NULL.
template <class Value, double (*Answer)(Kind, double, double, double)>
void three(const std::string &name, const Names &names, Kind kind, duckdb::ExpressionState &state,
           duckdb::DataChunk &args, duckdb::Vector &result) {
    refusing(name, [&] {
        const bool propagate = propagates_nan(state);
        duckdb::TernaryExecutor::Execute<Value, double, double, Value>(
            args.data.at(0), args.data.at(1), args.data.at(2), result,
            [&](Value x, double first, double second) {
                const auto value = static_cast<double>(x);
                check_nan(propagate, name, names.at(0), value);
                check_nan(propagate, name, names.at(1), first);
                check_nan(propagate, name, names.at(2), second);
                return static_cast<Value>(Answer(kind, value, first, second));
            });
    });
}

/// Return the body of sqlearn_<family>_<kind>, one overload's.
/// @tparam Value The value argument's and the answer's type: double or float.
/// @param shape The family and its parameters.
/// @param kind What it gives.
/// @return The body DuckDB calls a chunk at a time.
template <class Value> duckdb::scalar_function_t body(const Shape &shape, Kind kind) {
    auto name = dist::sql_name(shape.family, kind);
    Names names;
    names.at(0) = dist::first_argument(kind);
    for (std::size_t i = 0; i < shape.parameters.size(); ++i) {
        names.at(i + 1) = shape.parameters.subspan(i, 1).front();
    }
    switch (shape.family) {
    case Family::norm:
        return [name = std::move(name), names, kind](duckdb::DataChunk &args,
                                                     duckdb::ExpressionState &state,
                                                     duckdb::Vector &result) {
            three<Value, &dist::norm>(name, names, kind, state, args, result);
        };
    case Family::t:
        return [name = std::move(name), names, kind](duckdb::DataChunk &args,
                                                     duckdb::ExpressionState &state,
                                                     duckdb::Vector &result) {
            two<Value, &dist::t>(name, names, kind, state, args, result);
        };
    case Family::chi2:
        return [name = std::move(name), names, kind](duckdb::DataChunk &args,
                                                     duckdb::ExpressionState &state,
                                                     duckdb::Vector &result) {
            two<Value, &dist::chi2>(name, names, kind, state, args, result);
        };
    case Family::f:
        return [name = std::move(name), names, kind](duckdb::DataChunk &args,
                                                     duckdb::ExpressionState &state,
                                                     duckdb::Vector &result) {
            three<Value, &dist::f>(name, names, kind, state, args, result);
        };
    }
    throw core::PreconditionError("body: a family outside sqlearn's four",
                                  std::source_location::current());
}

/// Build one overload of sqlearn_<family>_<kind>: x (or p) of `value_type`,
/// then the family's parameters, each DOUBLE and named, the result of
/// `value_type`; NULL in, NULL out by DuckDB's default; fallible, since a
/// refusal stops the query.
/// @param shape The family and its parameters.
/// @param kind What it gives.
/// @param value_type DOUBLE or FLOAT.
/// @return The function, to register.
duckdb::ScalarFunction make_function(const Shape &shape, Kind kind,
                                     const duckdb::LogicalType &value_type) {
    duckdb::vector<duckdb::FunctionParameter> parameters;
    parameters.emplace_back(duckdb::Identifier(dist::first_argument(kind)), value_type);
    for (const auto parameter : shape.parameters) {
        parameters.emplace_back(duckdb::Identifier(parameter), duckdb::LogicalType::DOUBLE);
    }
    const bool single = value_type == duckdb::LogicalType::FLOAT;
    duckdb::ScalarFunction made(duckdb::Identifier(dist::sql_name(shape.family, kind)),
                                duckdb::FunctionSignature(std::move(parameters), value_type),
                                single ? body<float>(shape, kind) : body<double>(shape, kind));
    made.SetFallible();
    return made;
}

/// Refuse a value of `sqlearn_nan` that is neither of the two in any case
/// ('Propagate' is 'propagate'), at SET, in
/// sqlearn's form (an unset option is its default, 'refuse').
/// @param value The value being set; a RESET gives the default.
/// @throws duckdb::InvalidInputException when it is neither.
void check_nan_setting(duckdb::ClientContext &, duckdb::SetScope, duckdb::Value &value) {
    const auto text = value.ToString();
    const auto read = lowered(text);
    if (read == refuse_nan || read == propagate_nan) {
        // Kept in lower case, the form propagates_nan compares.
        value = duckdb::Value(read);
        return;
    }
    throw duckdb::InvalidInputException(message(
        nan_setting, std::format("'{}' is neither '{}' nor '{}'", text, refuse_nan, propagate_nan),
        "sqlearn_nan decides what a NaN argument of a sqlearn_* distribution function does: it "
        "is refused, or answered with NaN",
        std::format("SET {} = '{}' (the default) or SET {} = '{}'", nan_setting, refuse_nan,
                    nan_setting, propagate_nan)));
}

/// Register `sqlearn_nan`, a VARCHAR option, 'refuse' by default.
/// @param db The database being opened.
void register_nan_setting(duckdb::DatabaseInstance &db) {
    duckdb::DBConfig::GetConfig(db).AddExtensionOption(
        duckdb::Identifier(std::string(nan_setting)),
        "What a NaN argument of a sqlearn_* distribution function does: 'refuse' (the default) "
        "stops the query, 'propagate' answers NaN",
        duckdb::LogicalType::VARCHAR, duckdb::Value(std::string(refuse_nan)), check_nan_setting);
}

} // namespace

void register_dist(duckdb::ExtensionLoader &loader) {
    register_nan_setting(loader.GetDatabaseInstance());
    for (const auto &shape : shapes) {
        for (const auto kind : kinds) {
            duckdb::ScalarFunctionSet set(duckdb::Identifier(dist::sql_name(shape.family, kind)));
            set.AddFunction(make_function(shape, kind, duckdb::LogicalType::DOUBLE));
            set.AddFunction(make_function(shape, kind, duckdb::LogicalType::FLOAT));
            loader.RegisterFunction(std::move(set));
        }
    }
}

} // namespace sq::extension
