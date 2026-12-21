/// @file
/// Reading an input (the old `_inputs.py`): whatever DuckDB's Python reads,
/// recognised and registered by duckdb-python's own replacement scan and
/// source registry, read in place, and keyed by its content; a stream, which
/// can be read only once, copied once into sqlearn's private database (spec
/// §4.2, §4.3).
#pragma once

#include <nanobind/nanobind.h>

#include <memory>

// IWYU pragma: begin_keep
namespace duckdb {
class SourceHandle;
} // namespace duckdb
// IWYU pragma: end_keep

namespace sq::bindings {

class OwnedTable;

/// An input read as a DuckDB relation on the session's connection, with its
/// key and schema. It holds the registration of what it reads: dropping it
/// unregisters the name from duckdb-python's source registry, so sqlearn never
/// keeps the user's data alive (ADR 0076). A stream's source holds its copy
/// instead, dropped with it. Made and dropped with the GIL held.
class Source {
public:
    /// Hold what `read` made.
    /// @param relation The relation, a `duckdb.DuckDBPyRelation`.
    /// @param key A tuple that changes whenever the data changes.
    /// @param schema A list of `(name, DuckDBPyType)`.
    /// @param stable The key the same in any process, or null for None.
    /// @param origin Where the input comes from, or null for None.
    /// @param handle The registration, or null when nothing was registered.
    /// @param copy A stream's copy, or null when the input is read in place.
    Source(nanobind::object relation, nanobind::object key, nanobind::object schema,
           nanobind::object stable, nanobind::object origin,
           std::shared_ptr<duckdb::SourceHandle> handle, std::unique_ptr<OwnedTable> copy);
    Source(const Source &) = delete;
    Source(Source &&) = delete;
    Source &operator=(const Source &) = delete;
    Source &operator=(Source &&) = delete;
    ~Source();

    /// @return The relation.
    [[nodiscard]] nanobind::object relation() const { return relation_; }
    /// @return The key.
    [[nodiscard]] nanobind::object key() const { return key_; }
    /// @return The schema.
    [[nodiscard]] nanobind::object schema() const { return schema_; }
    /// @return The stable key, None when there is none.
    [[nodiscard]] nanobind::object stable() const { return none_if_null(stable_); }
    /// @return The origin, None when there is none.
    [[nodiscard]] nanobind::object origin() const { return none_if_null(origin_); }

private:
    /// Return `value`, or None for a null object.
    /// @param value A Python object or null.
    /// @return It, or None.
    [[nodiscard]] static nanobind::object none_if_null(const nanobind::object &value);

    nanobind::object relation_;
    nanobind::object key_;
    nanobind::object schema_;
    nanobind::object stable_; // null for None
    nanobind::object origin_; // null for None
    // Last, so they are destroyed first: the name, or the copy, goes before
    // the relation that reads it.
    std::shared_ptr<duckdb::SourceHandle> handle_;
    std::unique_ptr<OwnedTable> copy_;
};

/// Read `data` in place, and key it when asked: a string or a path by what
/// it names, anything else by its content. A stream is copied once either
/// way. The GIL must be held.
/// @param data The user's object.
/// @param learning Whether the read is for learning, which a table of a
///        database file edited in place warns of (only when keyed).
/// @param keyed Whether to key it; else its key and stable key are None and
///        nothing is read for them, as `learn` and `apply` read.
/// @return The source.
[[nodiscard]] std::unique_ptr<Source> read(const nanobind::object &data, bool learning, bool keyed);

/// Add `Source`, `read` and `_live_sources`, their leak check's hook, to the
/// module.
/// @param m The _native module.
void add_inputs(nanobind::module_ &m);

} // namespace sq::bindings
