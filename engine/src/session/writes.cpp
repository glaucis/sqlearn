/// @file
/// The write count: a commit hook on each connection counting each attached
/// database's writing commits (spec 4.2, the trial's T1 to T3).
///
/// DuckDB frees each per-database transaction that changed nothing during the
/// commit, before `TransactionCommit` runs, so the hook never reads them
/// there. It counts the meta-transaction's `ModifiedDatabase()`, which lives
/// through the commit (one transaction writes to one attached database), and
/// adds what each statement's end noted while the per-database transactions
/// still lived: the temporary database's writes, which `ModifiedDatabase()`
/// leaves out. A rollback forgets what was noted.
#include "session/writes.hpp"

#include "duckdb/common/helper.hpp"
#include "duckdb/common/optional_ptr.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/unique_ptr.hpp"
// duckdb::vector, the list OpenedTransactions returns: include-what-you-use
// counts it used, misc-include-cleaner does not.
// duckdb::PreparedStatementMode, in OnFinalizePrepare's signature:
// misc-include-cleaner counts it used, include-what-you-use takes it from
// client_context_state.hpp.
#include "duckdb/common/enums/prepared_statement_mode.hpp" // IWYU pragma: keep
#include "duckdb/common/enums/statement_type.hpp"
#include "duckdb/common/vector.hpp" // IWYU pragma: keep
#include "duckdb/main/attached_database.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/client_context_state.hpp"
#include "duckdb/main/config.hpp"
#include "duckdb/main/connection_manager.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/extension_callback_manager.hpp"
#include "duckdb/main/prepared_statement_data.hpp"
#include "duckdb/planner/extension_callback.hpp"
#include "duckdb/transaction/meta_transaction.hpp"
#include "duckdb/transaction/transaction.hpp"
#include "duckdb/transaction/transaction_context.hpp"

#include <algorithm>
#include <array>
#include <atomic>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
// std::string, the key GetOrCreate takes: include-what-you-use counts it used,
// misc-include-cleaner does not.
#include <string> // IWYU pragma: keep
#include <utility>

namespace sq::session {

namespace {

/// The key of the hook in a connection's registered states.
constexpr const char *state_key = "sqlearn_write_count";

/// A new id of a database instance, never given twice in the process.
std::uint64_t new_instance_id() {
    static std::atomic<std::uint64_t> next{1};
    return next++;
}

/// Held while installing, so two threads installing on one instance register
/// one callback.
std::mutex &install_lock() {
    static std::mutex lock;
    return lock;
}

/// The counts of one database instance, shared by its connections' hooks.
struct Counts {
    const std::uint64_t instance = new_instance_id();
    std::mutex lock;
    std::map<DatabaseId, std::uint64_t> writes;
    /// The settings generation (ruling 8): moved by each statement that may
    /// set or reset a setting or a variable, on any hooked connection.
    std::atomic<std::uint64_t> settings{0};
};

/// Say whether a statement of this type may set or reset a setting or a
/// variable, in any scope. A list of what cannot, not of what can: any other
/// type (`SET`, `RESET`, `USE`, `SET VARIABLE`, `PRAGMA`, `CALL`, `LOAD`,
/// `EXECUTE`, `EXPLAIN ANALYZE`, a statement of an extension, ...) moves the
/// generation, so one DuckDB adds later moves it too.
/// @param type The statement's type.
/// @return True when it may.
bool may_set(duckdb::StatementType type) {
    using enum duckdb::StatementType;
    constexpr auto cannot = std::to_array<duckdb::StatementType>({
        SELECT_STATEMENT,
        INSERT_STATEMENT,
        UPDATE_STATEMENT,
        DELETE_STATEMENT,
        CREATE_STATEMENT,
        ALTER_STATEMENT,
        DROP_STATEMENT,
        TRANSACTION_STATEMENT,
        COPY_STATEMENT,
        ANALYZE_STATEMENT,
        VACUUM_STATEMENT,
        ATTACH_STATEMENT,
        DETACH_STATEMENT,
        MERGE_INTO_STATEMENT,
        RELATION_STATEMENT,
        CREATE_FUNC_STATEMENT,
        EXPORT_STATEMENT,
        COPY_DATABASE_STATEMENT,
    });
    return std::ranges::find(cannot, type) == cannot.end();
}

/// The hook on one connection. DuckDB calls a connection's hooks from the
/// thread running its query, one at a time, so `noted_` needs no lock.
class WriteHook : public duckdb::ClientContextState {
public:
    explicit WriteHook(std::shared_ptr<Counts> counts) : counts_(std::move(counts)) {}

    /// Asked for so that DuckDB calls `OnFinalizePrepare`, the one hook that
    /// names a statement's type; it binds each statement on a copy for it.
    bool CanRequestRebind() override { return true; }

    /// A statement that may set something moves the generation when it is
    /// prepared and again when the next statement ends: through `Query` the
    /// next end is its own, after the change, and a prepared statement's
    /// `Execute` runs a statement prepared anew. See `settings_generation`
    /// for what is left.
    duckdb::RebindQueryInfo OnFinalizePrepare(duckdb::ClientContext & /*context*/,
                                              duckdb::PreparedStatementData &prepared,
                                              duckdb::PreparedStatementMode /*mode*/) override {
        if (may_set(prepared.statement_type)) {
            ++counts_->settings;
            setting_ = true;
        }
        return duckdb::RebindQueryInfo::DO_NOT_REBIND;
    }

    void StatementEnd(duckdb::ClientContext &context,
                      duckdb::optional_ptr<duckdb::ErrorData> /*error*/) override {
        if (setting_) {
            ++counts_->settings;
            setting_ = false;
        }
        if (!context.transaction.HasActiveTransaction()) {
            return;
        }
        auto &meta = duckdb::MetaTransaction::Get(context);
        for (auto &db : meta.OpenedTransactions()) {
            auto opened = meta.TryGetTransaction(db.get());
            if (opened && !opened->IsReadOnly()) {
                noted_.insert(db.get().oid);
            }
        }
    }

    void TransactionCommit(duckdb::MetaTransaction &transaction,
                           duckdb::ClientContext & /*context*/) override {
        // Never a per-database transaction here: those that changed nothing
        // are freed already.
        if (auto modified = transaction.ModifiedDatabase()) {
            noted_.insert(modified->oid);
        }
        if (noted_.empty()) {
            // A commit that wrote nothing, as every read's: no count moves,
            // so the instance's lock is not taken.
            return;
        }
        const std::scoped_lock guard(counts_->lock);
        for (const auto oid : noted_) {
            ++counts_->writes[DatabaseId{.instance = counts_->instance, .oid = oid}];
        }
        noted_.clear();
    }

    void TransactionRollback(duckdb::MetaTransaction & /*transaction*/,
                             duckdb::ClientContext & /*context*/) override {
        noted_.clear();
    }

    void TransactionRollback(duckdb::MetaTransaction & /*transaction*/,
                             duckdb::ClientContext & /*context*/,
                             duckdb::optional_ptr<duckdb::ErrorData> /*error*/) override {
        noted_.clear();
    }

private:
    std::shared_ptr<Counts> counts_;
    std::set<std::uint64_t> noted_; // the oids written in the open transaction
    bool setting_ = false;          // a statement that may set something is running
};

/// The callback that puts the hook on each new connection of its instance.
class WriteCallback : public duckdb::ExtensionCallback {
public:
    void add(duckdb::ClientContext &context) const {
        context.registered_state->GetOrCreate<WriteHook>(state_key, counts_);
    }

    void OnConnectionOpened(duckdb::ClientContext &context) override { add(context); }

    [[nodiscard]] Counts &counts() const { return *counts_; }

private:
    std::shared_ptr<Counts> counts_ = std::make_shared<Counts>();
};

/// The instance's callback; `nullptr` when the hook is not installed.
WriteCallback *find(duckdb::DatabaseInstance &db) {
    for (const auto &callback : duckdb::ExtensionCallback::Iterate(db)) {
        if (auto *ours = dynamic_cast<WriteCallback *>(callback.get())) {
            return ours;
        }
    }
    return nullptr;
}

} // namespace

void install_write_count(duckdb::DatabaseInstance &db) {
    const std::scoped_lock guard(install_lock());
    if (find(db) != nullptr) {
        return;
    }
    // Registered before the open connections are walked: a connection opened
    // in between gets the hook from the callback, and GetOrCreate adds one.
    auto callback = duckdb::make_shared_ptr<WriteCallback>();
    duckdb::ExtensionCallback::Register(duckdb::DBConfig::GetConfig(db), callback);
    for (const auto &context : db.GetConnectionManager().GetConnectionList()) {
        callback->add(*context);
    }
}

std::optional<WriteCount> write_count(duckdb::ClientContext &context,
                                      const duckdb::AttachedDatabase &db) {
    const auto *ours = find(*context.db);
    if (ours == nullptr) {
        return std::nullopt;
    }
    auto &counts = ours->counts();
    const DatabaseId id{.instance = counts.instance, .oid = db.oid};
    const std::scoped_lock guard(counts.lock);
    const auto found = counts.writes.find(id);
    return WriteCount{.id = id, .count = found == counts.writes.end() ? 0 : found->second};
}

} // namespace sq::session

namespace sq::session {

std::optional<std::uint64_t> settings_generation(duckdb::ClientContext &context) {
    const auto *ours = find(*context.db);
    if (ours == nullptr) {
        return std::nullopt;
    }
    return ours->counts().settings.load();
}

} // namespace sq::session
