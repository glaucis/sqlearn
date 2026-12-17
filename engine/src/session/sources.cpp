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
#include "duckdb/catalog/catalog_entry/schema_catalog_entry.hpp"
#include "duckdb/catalog/catalog_entry/table_catalog_entry.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/enums/logical_operator_type.hpp"
#include "duckdb/common/enums/statement_type.hpp"
#include "duckdb/common/file_system.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/optional_ptr.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/typedefs.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp" // IWYU pragma: keep
#include "duckdb/function/aggregate_function.hpp"
#include "duckdb/function/scalar_function.hpp"
#include "duckdb/function/table_function.hpp"
#include "duckdb/main/attached_database.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/database_manager.hpp"
#include "duckdb/main/query_parameters.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/parser.hpp"
#include "duckdb/parser/sql_statement.hpp"
#include "duckdb/planner/expression.hpp"
#include "duckdb/planner/expression/bound_aggregate_expression.hpp"
#include "duckdb/planner/expression/bound_function_expression.hpp"
#include "duckdb/planner/expression_iterator.hpp"
#include "duckdb/planner/logical_operator.hpp"
#include "duckdb/planner/operator/logical_get.hpp"
#include "duckdb/planner/planner.hpp"
#include "duckdb/transaction/transaction_context.hpp"

#include <algorithm>
#include <exception>
#include <format>
// std::back_inserter: misc-include-cleaner counts it used, include-what-you-use
// takes it from another header.
#include <iterator> // IWYU pragma: keep
// std::default_delete, the deleter of a plan node: include-what-you-use counts
// it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <ranges>
#include <string>
#include <string_view>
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

/// Name each expression of a node outside the allowed list: a projection
/// may only pass a column through.
/// @param op The node.
/// @return The doubts, by name.
std::vector<std::string> expression_doubts(duckdb::LogicalOperator &op) {
    std::vector<std::string> doubts;
    std::vector<duckdb::Expression *> stack;
    for (auto &expression : op.expressions) {
        stack.push_back(expression.get());
    }
    while (!stack.empty()) {
        auto *expression = stack.back();
        stack.pop_back();
        const auto kind = expression->GetExpressionClass();
        if (kind == duckdb::ExpressionClass::BOUND_FUNCTION) {
            const auto &function = expression->Cast<duckdb::BoundFunctionExpression>().Function();
            doubts.push_back("function " + function.GetName().GetIdentifierName());
        } else if (kind == duckdb::ExpressionClass::BOUND_AGGREGATE) {
            const auto &function = expression->Cast<duckdb::BoundAggregateExpression>().Function();
            doubts.push_back("aggregate " + function.GetName().GetIdentifierName());
        } else if (kind != duckdb::ExpressionClass::BOUND_COLUMN_REF) {
            doubts.push_back("expression " + duckdb::ExpressionClassToString(kind));
        }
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

/// Name what a node other than a table scan raises, its expressions apart:
/// any node but a projection, and a projection over a projection.
/// @param op The node.
/// @return The doubts, by name.
std::vector<std::string> node_doubts(const duckdb::LogicalOperator &op) {
    if (op.type != duckdb::LogicalOperatorType::LOGICAL_PROJECTION) {
        return {duckdb::LogicalOperatorToString(op.type)};
    }
    std::vector<std::string> doubts;
    for (const auto &child : op.children) {
        if (child->type == duckdb::LogicalOperatorType::LOGICAL_PROJECTION) {
            // A view's or a subquery's own projection: the name read is not a
            // table, and its entry must not be the table's.
            doubts.emplace_back("a projection over a projection (a view or a subquery)");
        }
    }
    return doubts;
}

/// Walk a bound plan with an explicit stack: a projection directly over
/// table scans, nothing else.
/// @param context The connection.
/// @param plan The plan's root.
/// @param resolved Where the tables and doubts go.
void walk(duckdb::ClientContext &context, duckdb::LogicalOperator &plan, Resolved &resolved) {
    std::vector<duckdb::LogicalOperator *> stack{&plan};
    while (!stack.empty()) {
        auto *op = stack.back();
        stack.pop_back();
        auto doubts = expression_doubts(*op);
        if (op->type == duckdb::LogicalOperatorType::LOGICAL_GET) {
            if (!op->children.empty()) {
                doubts.emplace_back("a table function over a query");
            }
            read_get(context, op->Cast<duckdb::LogicalGet>(), resolved);
        } else {
            std::ranges::move(node_doubts(*op), std::back_inserter(doubts));
            for (auto &child : op->children) {
                stack.push_back(child.get());
            }
        }
        std::ranges::move(doubts, std::back_inserter(resolved.doubts));
    }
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
            duckdb::Planner planner(context);
            planner.CreatePlan(std::move(parser.statements.front()));
            walk(context, *planner.plan, resolved);
            read_databases(context, planner.properties, resolved);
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
    std::vector<DatabaseId> wanted = resolved.read_databases;
    for (const auto &table : resolved.tables) {
        wanted.push_back(table.db);
    }
    std::ranges::sort(wanted);
    const auto [last, end] = std::ranges::unique(wanted);
    wanted.erase(last, end);
    auto parts = settings(context);
    if (!parts) {
        return std::nullopt;
    }
    std::optional<Sign> sign = Sign{.parts = *std::move(parts)};
    // A transaction of its own, so the attached databases are those
    // committed now; the counts themselves are read outside any snapshot.
    context.RunFunctionInTransaction([&] {
        const auto databases = duckdb::DatabaseManager::Get(context).GetDatabases(context);
        for (const auto &id : wanted) {
            const auto found =
                std::ranges::find_if(databases, [&](const auto &db) { return db->oid == id.oid; });
            if (found == databases.end()) {
                sign.reset(); // detached since it was bound
                return;
            }
            auto &db = **found;
            const auto counted = write_count(context, db);
            if (!counted || counted->id != id || written_elsewhere(db)) {
                sign.reset();
                return;
            }
#ifdef _WIN32
            // DuckDB's lock on a file attached read-only was not tried on
            // Windows (the trial's T5): another process may write it there.
            if (db.IsReadOnly()) {
                sign.reset();
                return;
            }
#endif
            sign->parts.push_back(part_of(*counted));
        }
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
    auto now = settings(context);
    if (!now) {
        return false;
    }
    std::ranges::sort(*now);
    std::vector<std::string> held;
    std::ranges::copy_if(sign.parts, std::back_inserter(held),
                         [](const std::string &part) { return part.starts_with("setting:"); });
    return held == *now; // the sign's parts are sorted
}

std::string source_of(const TableRef &table) {
    return std::format("table:{}:{}:{}.{}", table.db.instance, table.db.oid,
                       duckdb::SQLQuotedIdentifier::ToString(table.schema),
                       duckdb::SQLQuotedIdentifier::ToString(table.table));
}

} // namespace sq::session
