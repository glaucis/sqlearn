/// @file
/// What a query reads, and its sign (spec 4.2, the trial's T4, T6 and T7).
///
/// The query is bound, not optimized, in a transaction of its own, and its
/// plan walked with an explicit stack (ADR 0098). What the walk meets outside
/// the allowed list is a doubt, named; a doubt makes the sign untrusted, so
/// the read is hashed and nothing is remembered.
#include "session/sources.hpp"

#include "session/internal.hpp"
#include "session/signs.hpp"
#include "session/writes.hpp"

#include "duckdb/catalog/catalog.hpp"
#include "duckdb/catalog/catalog_entry.hpp"
#include "duckdb/catalog/catalog_entry/schema_catalog_entry.hpp"
#include "duckdb/catalog/catalog_entry/table_catalog_entry.hpp"
#include "duckdb/catalog/catalog_entry_retriever.hpp"
#include "duckdb/catalog/entry_lookup_info.hpp"
#include "duckdb/common/constants.hpp"
#include "duckdb/common/enums/catalog_type.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/enums/logical_operator_type.hpp"
#include "duckdb/common/enums/on_entry_not_found.hpp"
#include "duckdb/common/enums/statement_type.hpp"
#include "duckdb/common/enums/tableref_type.hpp"
#include "duckdb/common/file_system.hpp"
// duckdb::Cast's helper, for a catalog entry's Cast: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include "duckdb/common/helper.hpp" // IWYU pragma: keep
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/optional_ptr.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/typedefs.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp" // IWYU pragma: keep
#include "duckdb/function/aggregate_function.hpp"
#include "duckdb/function/function.hpp"
#include "duckdb/function/lambda_functions.hpp"
#include "duckdb/function/scalar_function.hpp"
#include "duckdb/function/table_function.hpp"
#include "duckdb/function/window_function.hpp"
#include "duckdb/main/attached_database.hpp"
#include "duckdb/main/client_config.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/client_data.hpp"
#include "duckdb/main/config.hpp"
#include "duckdb/main/database_manager.hpp"
#include "duckdb/main/query_parameters.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/main/user_settings.hpp"
#include "duckdb/parser/column_definition.hpp"
#include "duckdb/parser/column_list.hpp"
#include "duckdb/parser/parser.hpp"
#include "duckdb/parser/qualified_name.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/sql_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp"
#include "duckdb/parser/tableref/basetableref.hpp"
#include "duckdb/planner/binder.hpp"
#include "duckdb/planner/expression.hpp"
#include "duckdb/planner/expression/bound_aggregate_expression.hpp"
#include "duckdb/planner/expression/bound_function_expression.hpp"
#include "duckdb/planner/expression/bound_lambda_expression.hpp"
#include "duckdb/planner/expression/bound_window_expression.hpp"
#include "duckdb/planner/expression_iterator.hpp"
#include "duckdb/planner/logical_operator.hpp"
#include "duckdb/planner/logical_operator_visitor.hpp"
#include "duckdb/planner/operator/logical_get.hpp"
#include "duckdb/planner/planner.hpp"
// duckdb::BlockManager, what GetBlockManager gives for the cast:
// include-what-you-use counts it used, misc-include-cleaner does not.
#include "duckdb/storage/block_manager.hpp" // IWYU pragma: keep
#include "duckdb/storage/single_file_block_manager.hpp"
#include "duckdb/storage/storage_info.hpp"
#include "duckdb/storage/storage_manager.hpp"
#include "duckdb/transaction/transaction_context.hpp"

#include <algorithm>
#include <array>
// std::atomic, a catalog entry's timestamp: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <atomic> // IWYU pragma: keep
#include <chrono>
#include <exception>
#include <filesystem>
#include <format>
// std::hash, the digest of a view's filing: misc-include-cleaner counts it
// used, include-what-you-use takes it from sources.hpp.
#include <functional> // IWYU pragma: keep
// std::back_inserter: misc-include-cleaner counts it used, include-what-you-use
// takes it from another header.
#include <iterator> // IWYU pragma: keep
// std::default_delete, the deleter of a plan node: include-what-you-use counts
// it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

namespace sq::session {

namespace {

/// The identity of an attached database, or a doubt when it has none.
/// @param context The connection.
/// @param db The database.
/// @param doubts Where a doubt goes.
/// @return Its identity; instance 0 when the write count is not installed,
///         which is then a doubt.
DatabaseId identity(duckdb::ClientContext &context, const duckdb::AttachedDatabase &db,
                    std::vector<std::string> &doubts) {
    if (const auto counted = write_count(context, db)) {
        return counted->id;
    }
    doubts.emplace_back("the write count is not installed");
    return DatabaseId{.instance = 0, .oid = db.oid};
}

/// What a query may hold and still be trusted by its sign (spec 4.2, A4): a
/// node or expression class not here is a doubt by its name. Nothing on it
/// answers differently without a write to a database the sign counts, a
/// setting or a variable: a table scan reads DuckDB's own storage (checked
/// in `read_get`), and each function is checked in `function_doubt`. A
/// scalar macro leaves its body alone (the trial's T8), checked as any
/// other, and its database's count is in the sign (T7); a table macro leaves
/// no trace either, so a database holding one is a doubt (`table_macros`).
/// Accepted as it is: the content key follows the rows' order
/// (`row_number() OVER ()`), and a join or a window with no ORDER BY may give
/// another order at each read, and a LIMIT with no ORDER BY, `first`,
/// `any_value` or an unordered `list` other rows or values; while nobody
/// writes, the key remembered is given back, the key of one of those
/// answers: the same class as #116, not a stale answer.
struct Allowed {
    static constexpr auto nodes = std::to_array<duckdb::LogicalOperatorType>({
        duckdb::LogicalOperatorType::LOGICAL_GET,
        duckdb::LogicalOperatorType::LOGICAL_PROJECTION,
        duckdb::LogicalOperatorType::LOGICAL_FILTER,
        duckdb::LogicalOperatorType::LOGICAL_COMPARISON_JOIN,
        duckdb::LogicalOperatorType::LOGICAL_ANY_JOIN,
        duckdb::LogicalOperatorType::LOGICAL_CROSS_PRODUCT,
        duckdb::LogicalOperatorType::LOGICAL_ASOF_JOIN,
        duckdb::LogicalOperatorType::LOGICAL_AGGREGATE_AND_GROUP_BY,
        duckdb::LogicalOperatorType::LOGICAL_ORDER_BY,
        duckdb::LogicalOperatorType::LOGICAL_LIMIT,
        duckdb::LogicalOperatorType::LOGICAL_DISTINCT,
        duckdb::LogicalOperatorType::LOGICAL_UNION,
        duckdb::LogicalOperatorType::LOGICAL_EXCEPT,
        duckdb::LogicalOperatorType::LOGICAL_INTERSECT,
        duckdb::LogicalOperatorType::LOGICAL_WINDOW,
        duckdb::LogicalOperatorType::LOGICAL_CTE_REF,
        duckdb::LogicalOperatorType::LOGICAL_MATERIALIZED_CTE,
    });
    static constexpr auto expressions = std::to_array<duckdb::ExpressionClass>({
        duckdb::ExpressionClass::BOUND_COLUMN_REF,
        // A lambda body's reference to its own input (ruling 10).
        duckdb::ExpressionClass::BOUND_REF,
        duckdb::ExpressionClass::BOUND_CONSTANT,
        duckdb::ExpressionClass::BOUND_CONJUNCTION,
        duckdb::ExpressionClass::BOUND_OPERATOR,
        duckdb::ExpressionClass::BOUND_CASE,
        duckdb::ExpressionClass::BOUND_LAMBDA,
        duckdb::ExpressionClass::BOUND_LAMBDA_REF,
        // Each function among these three is checked by its own rule.
        duckdb::ExpressionClass::BOUND_FUNCTION,
        duckdb::ExpressionClass::BOUND_AGGREGATE,
        duckdb::ExpressionClass::BOUND_WINDOW,
    });
};

/// Say whether a function is DuckDB's own: its catalog entry in the system
/// catalog is `internal`, of the kind called, and was made by DuckDB itself,
/// in its system transaction (`SYSTEM_TRANSACTION_TIMESTAMP`, or 0 for an
/// entry made committed), as the built-in functions and an extension's are.
/// `internal` alone tells nothing: every `CreateScalarFunctionInfo` sets it,
/// a Python function's too. A function a user registers
/// (`ClientContext::RegisterFunction`: a Python or C API function) is made in
/// the connection's transaction, and its entry carries that commit's id; so
/// does a built-in set a user's function was merged into, which
/// `RegisterFunction` replaces (ruling 3 as amended). Accepted as they are:
/// a function of an extension the user loads (`LOAD`, also made in the
/// system transaction) counts as DuckDB's own; and a cast is the built-in
/// `__cast` whatever cast it runs, so a cast a user registers through the C
/// API is not told apart.
/// @param context The connection, in the binding's transaction.
/// @param type The entry's kind.
/// @param name The function's name.
/// @return True when it is.
bool built_in(duckdb::ClientContext &context, duckdb::CatalogType type,
              const duckdb::Identifier &name) {
    const auto entry = duckdb::Catalog::GetEntry(
        context,
        duckdb::EntryLookupInfo(type,
                                duckdb::QualifiedName(duckdb::Identifier::SystemCatalog(),
                                                      duckdb::Identifier::DefaultSchema(), name)),
        duckdb::OnEntryNotFound::RETURN_NULL);
    return entry && entry->internal && entry->type == type &&
           entry->timestamp.load() <= duckdb::SYSTEM_TRANSACTION_TIMESTAMP;
}

/// The doubt a bound function raises, if any: allowed only when DuckDB's own
/// (ruling 3) and `CONSISTENT`.
/// @param context The connection, in the binding's transaction.
/// @param type The catalog entry's kind.
/// @param what Its kind, for the doubt's name.
/// @param name Its name.
/// @param catalog The catalog the binder named for it, if any.
/// @param stability Its stability, as bound.
/// @return The doubt; `std::nullopt` when it is allowed.
std::optional<std::string> function_doubt(duckdb::ClientContext &context, duckdb::CatalogType type,
                                          std::string_view what, const duckdb::Identifier &name,
                                          const duckdb::Identifier &catalog,
                                          duckdb::FunctionStability stability) {
    const bool system =
        duckdb::IsInvalidCatalog(catalog) || catalog == duckdb::Identifier::SystemCatalog();
    if (system && stability == duckdb::FunctionStability::CONSISTENT &&
        built_in(context, type, name)) {
        return std::nullopt;
    }
    return std::format("{} {}", what, name.GetIdentifierName());
}

/// Push a lambda function's body for the walk: it lives in the function's
/// bind data (`ListLambdaBindData::lambda_expr`), not among its children, so
/// DuckDB's iterator never reaches it (ruling 10).
/// @param function A bound function.
/// @param stack The walk's stack, where the body goes.
/// @return A doubt when the function takes a lambda whose body sqlearn
///         cannot reach; `std::nullopt` otherwise.
std::optional<std::string> lambda_doubt(const duckdb::BoundFunctionExpression &function,
                                        std::vector<duckdb::Expression *> &stack) {
    const auto &info = function.BindInfo();
    const bool takes_lambda =
        function.Function().HasBindLambdaCallback() ||
        dynamic_cast<const duckdb::LambdaFunctionData *>(info.get()) != nullptr;
    if (!takes_lambda) {
        return std::nullopt;
    }
    const auto *data = dynamic_cast<const duckdb::ListLambdaBindData *>(info.get());
    if (data == nullptr || !data->lambda_expr) {
        return "a lambda of " + function.Function().GetName().GetIdentifierName() +
               " whose body is out of reach";
    }
    stack.push_back(data->lambda_expr.get());
    return std::nullopt;
}

/// The doubt a window raises: its aggregate's or its own function's.
/// @param context The connection, in the binding's transaction.
/// @param window The window.
/// @return The doubt; `std::nullopt` when it is allowed.
std::optional<std::string> window_doubt(duckdb::ClientContext &context,
                                        const duckdb::BoundWindowExpression &window) {
    if (const auto &function = window.AggregateFunction()) {
        return function_doubt(context, duckdb::CatalogType::AGGREGATE_FUNCTION_ENTRY, "aggregate",
                              function->GetName(), function->GetCatalogName(),
                              function->GetStability());
    }
    if (const auto &own = window.WindowFunction()) {
        return function_doubt(context, duckdb::CatalogType::WINDOW_FUNCTION_ENTRY,
                              "window function", own->GetName(), own->GetCatalogName(),
                              own->GetStability());
    }
    return "a window with no function";
}

/// The doubts one expression raises by itself, its children apart; a
/// lambda's body and captures go on the stack.
/// @param context The connection, in the binding's transaction.
/// @param expression The expression.
/// @param stack The walk's stack.
/// @param doubts Where the doubts go.
void one_expression(duckdb::ClientContext &context, duckdb::Expression &expression,
                    std::vector<duckdb::Expression *> &stack, std::vector<std::string> &doubts) {
    std::optional<std::string> doubt;
    const auto kind = expression.GetExpressionClass();
    if (kind == duckdb::ExpressionClass::BOUND_FUNCTION) {
        const auto &bound = expression.Cast<duckdb::BoundFunctionExpression>();
        const auto &function = bound.Function();
        doubt =
            function_doubt(context, duckdb::CatalogType::SCALAR_FUNCTION_ENTRY, "function",
                           function.GetName(), function.GetCatalogName(), function.GetStability());
        if (auto lambda = lambda_doubt(bound, stack)) {
            doubts.push_back(*std::move(lambda));
        }
    } else if (kind == duckdb::ExpressionClass::BOUND_LAMBDA) {
        // Its body and captures are no children to DuckDB's iterator
        // (expression_iterator.cpp): walked here.
        auto &lambda = expression.Cast<duckdb::BoundLambdaExpression>();
        if (lambda.LambdaExprMutable()) {
            stack.push_back(lambda.LambdaExprMutable().get());
        }
        for (auto &capture : lambda.CapturesMutable()) {
            stack.push_back(capture.get());
        }
    } else if (kind == duckdb::ExpressionClass::BOUND_AGGREGATE) {
        const auto &function = expression.Cast<duckdb::BoundAggregateExpression>().Function();
        doubt =
            function_doubt(context, duckdb::CatalogType::AGGREGATE_FUNCTION_ENTRY, "aggregate",
                           function.GetName(), function.GetCatalogName(), function.GetStability());
    } else if (kind == duckdb::ExpressionClass::BOUND_WINDOW) {
        doubt = window_doubt(context, expression.Cast<duckdb::BoundWindowExpression>());
    }
    if (doubt) {
        doubts.push_back(*std::move(doubt));
    }
}

/// Name each expression of a node outside the allowed list, its children
/// and the expressions a node keeps outside `expressions` (a join's
/// conditions, a group, an order, a limit) included, with an explicit stack.
/// @param context The connection, in the binding's transaction.
/// @param op The node.
/// @return The doubts, by name.
std::vector<std::string> expression_doubts(duckdb::ClientContext &context,
                                           duckdb::LogicalOperator &op) {
    std::vector<std::string> doubts;
    std::vector<duckdb::Expression *> stack;
    duckdb::LogicalOperatorVisitor::EnumerateExpressions(
        op, [&](duckdb::unique_ptr<duckdb::Expression> *child) { stack.push_back(child->get()); });
    while (!stack.empty()) {
        auto *expression = stack.back();
        stack.pop_back();
        const auto kind = expression->GetExpressionClass();
        if (std::ranges::find(Allowed::expressions, kind) == Allowed::expressions.end()) {
            doubts.push_back("expression " + duckdb::ExpressionClassToString(kind));
        }
        one_expression(context, *expression, stack, doubts);
        duckdb::ExpressionIterator::EnumerateChildren(
            *expression, [&](duckdb::Expression &child) { stack.push_back(&child); });
    }
    return doubts;
}

/// Read a table scan: the table it reads, or the doubt it is.
/// @param context The connection.
/// @param get The scan.
/// @param resolved Where the table or the doubt goes.
void read_get(duckdb::ClientContext &context, duckdb::LogicalGet &get, Resolved &resolved) {
    auto table = get.GetTable();
    if (!table) {
        resolved.doubts.push_back("table function " + get.function.GetName().GetIdentifierName());
        return;
    }
    if (get.at_clause) {
        resolved.doubts.emplace_back("a table read AT a version");
        return;
    }
    auto &catalog = table->ParentCatalog();
    if (!catalog.IsDuckCatalog()) {
        resolved.doubts.push_back("the database " + catalog.GetName().GetIdentifierName() +
                                  " of type " + catalog.GetCatalogType());
        return;
    }
    resolved.tables.push_back(TableRef{
        .db = identity(context, catalog.GetAttached(), resolved.doubts),
        .schema = table->schema.name.GetIdentifierName(),
        .table = table->name.GetIdentifierName(),
    });
}

/// Walk a bound plan with an explicit stack (ADR 0098): every node and
/// expression on the allowed list, every table scan a DuckDB table.
/// @param context The connection.
/// @param plan The plan's root.
/// @param resolved Where the tables and doubts go.
void walk(duckdb::ClientContext &context, duckdb::LogicalOperator &plan, Resolved &resolved) {
    std::vector<duckdb::LogicalOperator *> stack{&plan};
    while (!stack.empty()) {
        auto *op = stack.back();
        stack.pop_back();
        auto doubts = expression_doubts(context, *op);
        if (std::ranges::find(Allowed::nodes, op->type) == Allowed::nodes.end()) {
            doubts.push_back(duckdb::LogicalOperatorToString(op->type));
        }
        if (op->type == duckdb::LogicalOperatorType::LOGICAL_GET) {
            if (!op->children.empty()) {
                doubts.emplace_back("a table function over a query");
            }
            read_get(context, op->Cast<duckdb::LogicalGet>(), resolved);
        }
        for (auto &child : op->children) {
            stack.push_back(child.get());
        }
        std::ranges::move(doubts, std::back_inserter(resolved.doubts));
    }
}

/// Say whether a bound plan is a bare scan of one table: a projection of
/// column references alone directly over a table scan with no expression;
/// `classify` also requires a table with no generated column.
/// A generated column's expression is bound again at every read, and may
/// call a macro of another database, a temporary one, or one a name finds
/// first on the search path (ruling 9, narrowed).
/// @param plan The plan's root.
/// @return True when it is.
bool bare_scan(duckdb::LogicalOperator &plan) {
    if (plan.type != duckdb::LogicalOperatorType::LOGICAL_PROJECTION || plan.children.size() != 1) {
        return false;
    }
    const auto &scan = *plan.children.front();
    if (scan.type != duckdb::LogicalOperatorType::LOGICAL_GET || !scan.children.empty() ||
        !scan.expressions.empty()) {
        return false;
    }
    return std::ranges::all_of(plan.expressions, [](const auto &expression) {
        return expression->GetExpressionClass() == duckdb::ExpressionClass::BOUND_COLUMN_REF;
    });
}

/// The databases the binder records the query reading.
/// @param context The connection, in the binding's transaction.
/// @param properties The binding's properties.
/// @param resolved Where the databases and doubts go.
void read_databases(duckdb::ClientContext &context, const duckdb::StatementProperties &properties,
                    Resolved &resolved) {
    auto &manager = duckdb::DatabaseManager::Get(context);
    for (const auto &[name, catalog] : properties.read_databases) {
        const auto attached = manager.GetDatabase(context, name);
        if (!attached || attached->oid != catalog.catalog_oid) {
            resolved.doubts.push_back("the database " + name.GetIdentifierName() +
                                      " changed while it was bound");
            continue;
        }
        resolved.read_databases.push_back(identity(context, *attached, resolved.doubts));
    }
}

/// Say whether a database the query reads holds a table macro. A table
/// macro leaves no node in the bound plan (the trial's T8), so a query
/// reading a database that holds one is a doubt (ruling 3): broader than the
/// macro's use, never narrower.
/// @param context The connection, in the binding's transaction.
/// @param resolved Where the doubt goes.
/// @param properties The binding's properties.
void table_macros(duckdb::ClientContext &context, const duckdb::StatementProperties &properties,
                  Resolved &resolved) {
    auto &manager = duckdb::DatabaseManager::Get(context);
    for (const auto &[name, catalog] : properties.read_databases) {
        auto attached = manager.GetDatabase(context, name);
        if (!attached) {
            continue; // a doubt already, from `read_databases`
        }
        bool found = false;
        attached->GetCatalog().ScanSchemas(context, [&](duckdb::SchemaCatalogEntry &schema) {
            schema.Scan(context, duckdb::CatalogType::TABLE_MACRO_ENTRY,
                        [&](duckdb::CatalogEntry &entry) {
                            found = found || entry.type == duckdb::CatalogType::TABLE_MACRO_ENTRY;
                        });
        });
        if (found) {
            resolved.doubts.push_back("the database " + name.GetIdentifierName() +
                                      " holds a table macro");
        }
    }
}

/// The one name of a query that is exactly `SELECT * FROM <name>`: no alias,
/// no column names, no sample, no `AT`, nothing else in the query.
/// @param context The connection.
/// @param statement The parsed query.
/// @return The name's reference; `nullptr` for any other query.
const duckdb::BaseTableRef *named_ref(duckdb::ClientContext &context,
                                      const duckdb::SQLStatement &statement) {
    const auto &node = *statement.Cast<duckdb::SelectStatement>().node;
    if (node.type != duckdb::QueryNodeType::SELECT_NODE) {
        return nullptr;
    }
    const auto &select = node.Cast<duckdb::SelectNode>();
    if (!select.from_table || select.from_table->type != duckdb::TableReferenceType::BASE_TABLE) {
        return nullptr;
    }
    const auto &ref = select.from_table->Cast<duckdb::BaseTableRef>();
    if (!ref.alias.empty() || !ref.column_name_alias.empty() || ref.sample || ref.at_clause) {
        return nullptr;
    }
    // The same query with the name in it, as the parser makes it: equal
    // when nothing else is in the query.
    duckdb::Parser parser(context);
    parser.ParseQuery("SELECT * FROM x");
    auto &plain =
        parser.statements.front()->Cast<duckdb::SelectStatement>().node->Cast<duckdb::SelectNode>();
    plain.from_table = select.from_table->Copy();
    return select.Equals(&plain) ? &ref : nullptr;
}

/// What a name is, as the binder finds it: the same search path, the same
/// lookup (`Binder::Bind(BaseTableRef &)`); a name it finds nothing for is
/// a replacement scan, and a query.
/// @param context The connection, in the binding's transaction.
/// @param ref The name.
/// @param resolved Where the kind, the entry's identity and a doubt go.
void classify(duckdb::ClientContext &context, const duckdb::BaseTableRef &ref, Resolved &resolved) {
    duckdb::CatalogEntryRetriever retriever(context);
    const auto bound = duckdb::Binder::BindTableName(retriever, ref.GetQualifiedName());
    const duckdb::EntryLookupInfo lookup(duckdb::CatalogType::TABLE_ENTRY,
                                         duckdb::QualifiedName(ref.Table()));
    auto entry = retriever.GetEntry(duckdb::EntryLookupInfo(lookup, bound),
                                    duckdb::OnEntryNotFound::RETURN_NULL);
    if (!entry) {
        return;
    }
    Kind kind = Kind::query;
    bool plain = false;
    if (entry->type == duckdb::CatalogType::TABLE_ENTRY) {
        kind = Kind::table;
        // A generated column is bound again at every read, and its macro may
        // expand to a bare column reference, so the plan's shape alone cannot
        // tell: a table with one is never bare (`bare_scan` must hold too).
        plain = true;
        for (const auto &column : entry->Cast<duckdb::TableCatalogEntry>().GetColumns().Logical()) {
            plain = plain && !column.Generated();
        }
    } else if (entry->type == duckdb::CatalogType::VIEW_ENTRY) {
        kind = Kind::view;
    } else {
        return;
    }
    auto &catalog = entry->ParentCatalog();
    if (!catalog.IsDuckCatalog()) {
        return; // a doubt already, from the walk or `sign_of`
    }
    resolved.kind = kind;
    resolved.bare = plain;
    resolved.named_catalog = catalog.GetName().GetIdentifierName();
    resolved.named = TableRef{
        .db = identity(context, catalog.GetAttached(), resolved.doubts),
        .schema = entry->ParentSchema().name.GetIdentifierName(),
        .table = entry->name.GetIdentifierName(),
    };
}

/// The connection's variables as parts of a sign: each of
/// `ClientConfig::user_variables`, what `duckdb_variables()` lists, its value
/// written by `Value::ToSQLString`, which keeps NULL and the type
/// (`duckdb_variables()` gives `ToString`'s text, so a NULL there is the
/// text 'NULL').
/// @param context The connection.
/// @return `variable_part` of each.
std::vector<std::string> variables(duckdb::ClientContext &context) {
    std::vector<std::string> parts;
    for (const auto &[name, value] : duckdb::ClientConfig::GetConfig(context).user_variables) {
        parts.push_back(
            variable_part(name.GetIdentifierName(), value.type().ToString(), value.ToSQLString()));
    }
    return parts;
}

/// Say whether the parts of a sign with a prefix are those read again now.
/// @param sign The sign, its parts sorted.
/// @param prefix The parts' prefix.
/// @param now The parts read now; `std::nullopt` when they could not be.
/// @return True when equal.
bool held(const Sign &sign, std::string_view prefix, std::optional<std::vector<std::string>> now) {
    if (!now) {
        return false;
    }
    std::ranges::sort(*now);
    std::vector<std::string> kept;
    std::ranges::copy_if(sign.parts, std::back_inserter(kept),
                         [&](const std::string &part) { return part.starts_with(prefix); });
    return kept == *now;
}

/// The connection's settings as parts of a sign: every row of
/// `duckdb_settings()`, the connection's effective values, since a setting
/// can change a content key without a write (the text of a timestamp in a
/// struct follows `TimeZone`).
/// @param context The connection.
/// @return `"setting:<name>=<value>"` each; `std::nullopt` when DuckDB
///         refuses the query.
std::optional<std::vector<std::string>> settings(duckdb::ClientContext &context) {
    auto result =
        context.Query("SELECT name, value FROM duckdb_settings()", duckdb::QueryParameters());
    if (result->HasError()) {
        return std::nullopt;
    }
    std::vector<std::string> parts;
    for (auto chunk = result->Fetch(); chunk && chunk->size() != 0; chunk = result->Fetch()) {
        for (duckdb::idx_t row = 0; row < chunk->size(); ++row) {
            parts.push_back("setting:" + chunk->GetValue(0, row).ToString() + "=" +
                            chunk->GetValue(1, row).ToString());
        }
    }
    return parts;
}

/// DuckDB's own version of its global settings: it moves with each option
/// set, a statement's or not (`DBConfig::SetOption` from C++), and only goes
/// up (ruling 12).
/// @param context The connection.
/// @return `"settings-version:<n>"`.
std::string settings_version(duckdb::ClientContext &context) {
    return std::format("settings-version:{}",
                       duckdb::DBConfig::GetConfig(context).user_settings.GetSettings().version);
}

/// The connection's part of a sign: the settings generation and DuckDB's
/// settings version (read first, so a change between them and the values
/// is seen when they are read again after), its settings and its variables
/// (any query's: a table's generated column may read a variable).
/// @param context The connection.
/// @return The parts; `std::nullopt` when DuckDB refuses a query or the
///         write count is not installed.
std::optional<std::vector<std::string>> connection_parts(duckdb::ClientContext &context) {
    const auto generation = settings_generation(context);
    if (!generation) {
        return std::nullopt;
    }
    const auto version = settings_version(context);
    auto parts = settings(context);
    if (!parts) {
        return std::nullopt;
    }
    parts->push_back(std::format("settings-generation:{}", *generation));
    parts->push_back(version);
    std::ranges::move(variables(context), std::back_inserter(*parts));
    return parts;
}

/// Say whether an attached database may be written by another program
/// without DuckDB's commit: a catalog not DuckDB's own, or a remote path.
/// @param db The database.
/// @return True when it is.
bool written_elsewhere(duckdb::AttachedDatabase &db) {
    if (!db.GetCatalog().IsDuckCatalog()) {
        return true;
    }
    const auto &original = db.GetOriginalPath();
    return remote_database_path(db.StoredPath()) ||
           (original.has_value() && remote_database_path(*original));
}

/// The text of a database's part of a sign.
std::string part_of(const WriteCount &count) {
    return std::format("db:{}:{}:{}", count.id.instance, count.id.oid, count.count);
}

/// Add the write counts a sign holds. A table whose bound plan is a bare scan
/// (`Resolved::bare`) is hashed by its resolved, qualified name (ruling 9)
/// and reads nothing but its own storage, so its sign counts its own
/// database alone. Any other query, a table with a generated column among
/// them, binds names again at the hash (a view's body, a generated column's
/// macro, through the search path), so its sign counts every database
/// attached to the connection, its temporary and system databases included
/// (ruling 7): counts only go up, so an object made or changed anywhere (a
/// macro redefined, one made first on the search path) moves a count, and
/// the next read misses. A cost of the second: a write to any database,
/// sqlearn's own copy of a stream in `__sqlearn_feed` too, hashes every such
/// source once more.
/// @param context The connection, in a transaction.
/// @param databases The databases attached now.
/// @param resolved What the query reads; each of its databases must still be
///        attached.
/// @param sign The sign so far.
/// @return The sign; `std::nullopt` in doubt.
std::optional<Sign>
count_databases(duckdb::ClientContext &context,
                const duckdb::vector<duckdb::shared_ptr<duckdb::AttachedDatabase>> &databases,
                const Resolved &resolved, Sign sign) {
    const auto attached = [&](const DatabaseId &id) {
        return std::ranges::any_of(databases, [&](const auto &db) { return db->oid == id.oid; });
    };
    if (!std::ranges::all_of(resolved.read_databases, attached) ||
        !std::ranges::all_of(resolved.tables,
                             [&](const TableRef &table) { return attached(table.db); })) {
        return std::nullopt; // detached since it was bound
    }
    const bool own_only = resolved.kind == Kind::table && resolved.bare;
    for (const auto &db : databases) {
        if (own_only && db->oid != resolved.named.db.oid) {
            continue;
        }
        const auto counted = write_count(context, *db);
        if (!counted || written_elsewhere(*db)) {
            return std::nullopt;
        }
#ifdef _WIN32
        // DuckDB's lock on a file attached read-only was not tried on
        // Windows (the trial's T5): another process may write it there.
        if (!db->IsSystem() && !db->IsTemporary() && db->IsReadOnly()) {
            return std::nullopt;
        }
#endif
        sign.parts.push_back(part_of(*counted));
    }
    return sign;
}

/// A path DuckDB gives, in UTF-8, as the file system's (on Windows a
/// `std::string` would be read in the code page).
/// @param text The path.
/// @return The path.
std::filesystem::path utf8_path(const std::string &text) {
    return {std::u8string(text.begin(), text.end())};
}

/// One file's facts as a part of a sign, read through the file system
/// alone, never through DuckDB: its size and its modification time in
/// nanoseconds, or that it is missing (part 4 adds the rest of
/// `file_facts`).
/// @param path The file.
/// @param label What the file is to its database (`"db"`, `".wal"`, ...).
/// @param now The moment the facts are read.
/// @param fresh Set when the file was modified within `kTooFresh` of `now`.
/// @return The part; none when the file system cannot tell.
std::optional<std::string> facts_of(const std::filesystem::path &path, std::string_view label,
                                    std::filesystem::file_time_type now, bool &fresh) {
    std::error_code error;
    const auto status = std::filesystem::status(path, error);
    if (status.type() == std::filesystem::file_type::not_found) {
        return std::format("file-facts:{}:missing", label);
    }
    if (error || status.type() != std::filesystem::file_type::regular) {
        return std::nullopt;
    }
    const auto size = std::filesystem::file_size(path, error);
    if (error) {
        return std::nullopt;
    }
    const auto modified = std::filesystem::last_write_time(path, error);
    if (error) {
        return std::nullopt;
    }
    // A time in the future is fresh too: the clock may come back to it.
    fresh = fresh || modified > now - kTooFresh;
    return std::format(
        "file-facts:{}:{}:{}", label, size,
        std::chrono::duration_cast<std::chrono::nanoseconds>(modified.time_since_epoch()).count());
}

/// The part of a sign across attachments that its database's block manager
/// gives: the checkpoint iteration, which every checkpoint moves (a rewrite
/// of the same size, its time set back, still moves it), and the file's
/// random identifier, given when the file is made (another file renamed
/// over the path, even of the same iteration, has its own).
/// @param blocks The block manager.
/// @return The parts.
std::vector<std::string> block_parts(duckdb::SingleFileBlockManager &blocks) {
    // The identifier's 16 bytes, as DuckDB's header keeps them.
    const std::string_view bytes(
        // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast): bytes as chars
        reinterpret_cast<const char *>(blocks.GetDBIdentifier()),
        duckdb::MainHeader::DB_IDENTIFIER_LEN);
    std::string identifier;
    for (const char byte : bytes) {
        identifier += std::format("{:02x}", static_cast<unsigned char>(byte));
    }
    return {std::format("checkpoint-iteration:{}", blocks.GetCheckpointIteration()),
            "db-identifier:" + identifier};
}

/// Add the facts of a database's file and its write-ahead logs to a sign
/// across attachments.
/// @param storage The database's storage.
/// @param path Its file.
/// @param across Where the parts go, and whether one is too fresh.
/// @return False when the file system cannot tell, or the file DuckDB has
///         open is missing at its path (the path names something else).
bool file_parts(duckdb::StorageManager &storage, const std::filesystem::path &path,
                Across &across) {
    const auto now = std::filesystem::file_time_type::clock::now();
    const std::array<std::pair<std::string_view, std::filesystem::path>, 4> files{{
        {"db", path},
        {".wal", utf8_path(storage.GetWALPath())},
        {".wal.checkpoint", utf8_path(storage.GetCheckpointWALPath())},
        {".wal.recovery", utf8_path(storage.GetRecoveryWALPath())},
    }};
    for (const auto &[label, file] : files) {
        auto part = facts_of(file, label, now, across.fresh);
        if (!part || (label == "db" && part->ends_with(":missing"))) {
            return false;
        }
        across.sign.parts.push_back(*std::move(part));
    }
    return true;
}

/// `across_attachments` in the connection's transaction.
/// @param context The connection, in a transaction.
/// @param resolved What `resolve` gave, a bare table.
/// @param sign Its sign.
/// @return As `across_attachments`.
std::optional<Across> across_in_transaction(duckdb::ClientContext &context,
                                            const Resolved &resolved, const Sign &sign) {
    const auto databases = duckdb::DatabaseManager::Get(context).GetDatabases(context);
    const auto found = std::ranges::find_if(
        databases, [&](const auto &db) { return db->oid == resolved.named.db.oid; });
    if (found == databases.end()) {
        return std::nullopt;
    }
    auto &db = **found;
    if (db.IsSystem() || db.IsTemporary() || written_elsewhere(db)) {
        return std::nullopt;
    }
#ifdef _WIN32
    // DuckDB's lock on a file attached read-only was not tried on Windows
    // (the trial's T5).
    if (db.IsReadOnly()) {
        return std::nullopt;
    }
#endif
    // Written by no commit since it was attached: a commit's own changes
    // are not trusted to show in the file's facts.
    const auto counted = write_count(context, db);
    if (!counted || counted->id != resolved.named.db || counted->count != 0) {
        return std::nullopt;
    }
    auto &storage = db.GetStorageManager();
    if (storage.InMemory() || !storage.IsLoaded()) {
        return std::nullopt;
    }
    auto *blocks = dynamic_cast<duckdb::SingleFileBlockManager *>(&storage.GetBlockManager());
    if (blocks == nullptr) {
        return std::nullopt;
    }
    // A relative path names another file once the working folder changes,
    // while DuckDB keeps the one it opened.
    const auto path = utf8_path(storage.GetDBPath());
    if (!path.is_absolute()) {
        return std::nullopt;
    }
    std::error_code error;
    const auto real = std::filesystem::canonical(path, error);
    if (error) {
        return std::nullopt;
    }
    Across across{.source = {}, .sign = {}, .fresh = false};
    if (!file_parts(storage, path, across)) {
        return std::nullopt;
    }
    std::ranges::move(block_parts(*blocks), std::back_inserter(across.sign.parts));
    // The attachment's own parts go; the settings, the variables and the
    // settings generation stay (rulings 4 and 8).
    std::ranges::copy_if(sign.parts, std::back_inserter(across.sign.parts),
                         [](const std::string &part) {
                             return !part.starts_with("db:") && !part.starts_with("table:");
                         });
    std::ranges::sort(across.sign.parts);
    const auto utf8 = real.u8string();
    const std::string file(utf8.begin(), utf8.end());
    across.source = std::format("file-table:{}:{}:{}.{}", file.size(), file,
                                duckdb::SQLQuotedIdentifier::ToString(resolved.named.schema),
                                duckdb::SQLQuotedIdentifier::ToString(resolved.named.table));
    return across;
}

} // namespace

Resolved resolve(duckdb::ClientContext &context, std::string_view sql) {
    Resolved resolved;
    try {
        duckdb::Parser parser(context);
        parser.ParseQuery(std::string(sql));
        if (parser.statements.size() != 1 ||
            parser.statements.front()->type != duckdb::StatementType::SELECT_STATEMENT) {
            resolved.doubts.emplace_back("not one SELECT statement");
            return resolved;
        }
        context.RunFunctionInTransaction([&] {
            const auto *ref = named_ref(context, *parser.statements.front());
            if (ref) {
                classify(context, *ref, resolved);
            }
            duckdb::Planner planner(context);
            planner.CreatePlan(std::move(parser.statements.front()));
            walk(context, *planner.plan, resolved);
            resolved.bare = resolved.bare && bare_scan(*planner.plan);
            read_databases(context, planner.properties, resolved);
            if (resolved.kind != Kind::table) {
                table_macros(context, planner.properties, resolved);
            }
        });
    } catch (const std::exception &error) {
        // The read that follows names DuckDB's refusal; here it is a doubt.
        resolved.doubts.push_back(std::string("DuckDB cannot bind it: ") + error.what());
    }
    return resolved;
}

std::optional<Sign> sign_of(duckdb::ClientContext &context, const Resolved &resolved) {
    if (!resolved.doubts.empty() || !context.transaction.IsAutoCommit()) {
        return std::nullopt;
    }
    auto parts = connection_parts(context);
    if (!parts) {
        return std::nullopt;
    }
    for (const auto &table : resolved.tables) {
        parts->push_back(source_of(table));
    }
    std::optional<Sign> sign = Sign{.parts = *std::move(parts)};
    // A transaction of its own, so the attached databases are those
    // committed now; the counts themselves are read outside any snapshot.
    context.RunFunctionInTransaction([&] {
        const auto databases = duckdb::DatabaseManager::Get(context).GetDatabases(context);
        sign = count_databases(context, databases, resolved, *std::move(sign));
    });
    if (sign) {
        std::ranges::sort(sign->parts);
    }
    return sign;
}

bool remote_database_path(std::string_view path) {
    return detail::remote(path) || duckdb::FileSystem::IsRemoteFile(std::string(path));
}

bool settings_unchanged(duckdb::ClientContext &context, const Sign &sign) {
    if (!held(sign, "setting:", settings(context))) {
        return false;
    }
    // Last, after the values: a setting changed and changed back during the
    // read leaves the values equal and the generation or the version moved
    // (rulings 8 and 12).
    const auto generation = settings_generation(context);
    const auto has = [&](const std::string &part) {
        return std::ranges::find(sign.parts, part) != sign.parts.end();
    };
    return generation && has(std::format("settings-generation:{}", *generation)) &&
           has(settings_version(context));
}

bool variables_unchanged(duckdb::ClientContext &context, const Sign &sign) {
    return held(sign, "variable:", variables(context));
}

std::string variable_part(std::string_view name, std::string_view type, std::string_view value) {
    return std::format("variable:{}:{}={}:{}:{}", name.size(), name, type.size(), type, value);
}

std::string rebound_source_of(duckdb::ClientContext &context, std::string_view sql,
                              const Resolved &resolved, const Sign &sign) {
    // The settings and variables enter as a digest: the sign holds them
    // whole, so two connections sharing a digest share an entry and only
    // hash more, never answer stale.
    std::string connection;
    for (const auto &part : sign.parts) {
        if (part.starts_with("setting:") || part.starts_with("variable:")) {
            connection += std::format("{}:{}", part.size(), part);
        }
    }
    // Each connection has a temporary database of its own, whose count the
    // sign holds: its oid keeps two connections' entries apart.
    return std::format("rebound:{}:temp {}:{:016x}:{}", source_of(resolved.named),
                       context.client_data->temporary_objects->oid,
                       std::hash<std::string>{}(connection), sql);
}

std::string qualified_sql(const Resolved &resolved) {
    return std::format("SELECT * FROM {}.{}.{}",
                       duckdb::SQLQuotedIdentifier::ToString(resolved.named_catalog),
                       duckdb::SQLQuotedIdentifier::ToString(resolved.named.schema),
                       duckdb::SQLQuotedIdentifier::ToString(resolved.named.table));
}

bool still_attached(duckdb::ClientContext &context, const Resolved &resolved) {
    bool same = false;
    context.RunFunctionInTransaction([&] {
        const auto db = duckdb::DatabaseManager::Get(context).GetDatabase(
            context, duckdb::Identifier(resolved.named_catalog));
        same = db && db->oid == resolved.named.db.oid;
    });
    return same;
}

std::optional<Across> across_attachments(duckdb::ClientContext &context, const Resolved &resolved,
                                         const Sign &sign) {
    if (resolved.kind != Kind::table || !resolved.bare) {
        return std::nullopt;
    }
    std::optional<Across> across;
    try {
        context.RunFunctionInTransaction(
            [&] { across = across_in_transaction(context, resolved, sign); });
    } catch (const std::exception &) {
        return std::nullopt; // in doubt: the read goes by its attachment alone
    }
    return across;
}

std::string source_of(const TableRef &table) {
    return std::format("table:{}:{}:{}.{}", table.db.instance, table.db.oid,
                       duckdb::SQLQuotedIdentifier::ToString(table.schema),
                       duckdb::SQLQuotedIdentifier::ToString(table.table));
}

} // namespace sq::session
