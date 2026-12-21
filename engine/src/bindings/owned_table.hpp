/// @file
/// The hold of Python's objects on a table of sqlearn's private database
/// (`feed::FeedTable`): dropped with the last of them, on whatever thread that
/// is, with the GIL or without.
#pragma once

#include "feed/tables.hpp"

#include <nanobind/nanobind.h>

#include <memory>
#include <string>
// OwnedTable's move: include-what-you-use wants it in one unit, not in another.
#include <utility> // IWYU pragma: keep

namespace sq::bindings {

/// A table of the private database, dropped with this, or at the next `read`
/// when the drop fails. The drop runs on a connection of its own to the
/// instance, and takes no lock of sqlearn's, nor the user's connection's or its
/// claim, so it waits for nothing the thread that drops it may hold: the
/// user's connection may be busy, claimed or in a transaction, whose view of
/// the table DuckDB keeps until it ends.
class OwnedTable {
public:
    /// Hold a table.
    /// @param table Its hold, not null.
    explicit OwnedTable(std::unique_ptr<feed::FeedTable> table) : table_(std::move(table)) {}
    OwnedTable(const OwnedTable &) = delete;
    OwnedTable(OwnedTable &&) = delete;
    OwnedTable &operator=(const OwnedTable &) = delete;
    OwnedTable &operator=(OwnedTable &&) = delete;

    /// Drop the table, without the GIL: DuckDB's threads may want it. Python
    /// drops its objects with the GIL held, DuckDB a view's sources without,
    /// so it is taken first, to be let go.
    ~OwnedTable() {
        const nanobind::detail::cleanup_guard gil{};
        if (!gil) {
            // A finished interpreter leaves the in-memory table to the
            // process's end.
            table_->forget();
            return;
        }
        const nanobind::gil_scoped_release release;
        table_.reset();
    }

    /// @return The table's qualified name, each part quoted.
    [[nodiscard]] const std::string &name() const noexcept { return table_->name(); }

private:
    std::unique_ptr<feed::FeedTable> table_; ///< never null, till it is dropped
};

} // namespace sq::bindings
