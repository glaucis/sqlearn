/// @file
/// The forms a hand-over gives: numpy's matrix, and pandas, Polars and Arrow
/// (spec §4.3 of docs/specs/native-engine-g4-hand-overs.md, ADR 0041), which
/// DuckDB's own converters make, from one run of one query that gives the
/// target beside the features; sqlearn turns the text features into the form's
/// categories.
#pragma once

#include "feed/feed.hpp"
#include "query/query.hpp"

#include "duckdb/common/types.hpp"
#include "duckdb/main/connection.hpp"

#include <nanobind/nanobind.h>

#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace sq::bindings {

/// A text feature.
struct Text {
    std::string name;
    /// An ENUM's declared values, in their order; nothing for other text.
    std::optional<std::vector<std::string>> declared;
};

/// The text features of a frame, in its columns' order.
using Texts = std::vector<Text>;

/// Return a feature as a text one, when it is: a VARCHAR, collated or not, an
/// alias of it such as JSON, or an ENUM.
/// @param name Its name.
/// @param type Its type, as the query gives it.
/// @return It, or nothing for any other type.
[[nodiscard]] std::optional<Text> text_of(const std::string &name, const duckdb::LogicalType &type);

/// Read the lists of categories a caller passes, refused when they would give
/// a value two codes or none. The GIL must be held.
/// @param categories A dict of str to list of str, or None.
/// @return A dict of its own; the lists are the caller's, never changed.
/// @throws core::Error For anything but such a dict, or a list that names a
///         value twice: a bug in sqlearn, whose hand-over gives the lists.
[[nodiscard]] nanobind::dict known_categories(nanobind::handle categories);

/// Turn a frame's text features into the form's categories: pandas'
/// `category`, Polars' `Enum`, Arrow's dictionary of 32-bit codes. A
/// feature's list is the one known, else an ENUM's declared values, else
/// nothing; the values of the frame it lacks follow, sorted by Unicode code
/// point. So a known value has the same code in every frame, of one row or of
/// all, and no value is ever dropped. A missing value stays missing. The GIL
/// must be held and no lock: this is the user's libraries' Python.
/// @param frame The features, as DuckDB's converter made them, each name once;
///        a text feature that is no ENUM as plain VARCHAR. A pandas one is
///        changed in place.
/// @param form "pandas", "polars" or "arrow".
/// @param texts Its text features.
/// @param categories The lists known, as `known_categories` gives them. Each
///        text feature's whole list is put into it: a caller whose frames must
///        not learn from each other passes a copy of the dict for each.
/// @return The frame.
/// @throws nanobind::python_error What the library raises.
[[nodiscard]] nanobind::object as_categories(nanobind::object frame, std::string_view form,
                                             const Texts &texts, nanobind::dict categories);

/// Give a matrix to numpy, which owns its memory from then on: no value is
/// copied. The GIL must be held.
/// @param matrix The matrix.
/// @return The array: float64, row-major, writable.
[[nodiscard]] nanobind::object numpy_matrix(feed::Matrix matrix);

/// The query a frame is made from. Its columns are named by place, `x0`, `x1`
/// and on for the features, `y` for the target and `missing` for whether it is
/// a SQL NULL, so no name of the user's
/// meets another or a rule of DuckDB's converters.
struct FrameQuery {
    std::string sql;
    std::vector<std::string> features; ///< the names the frame's columns get
    Texts texts;                       ///< the text ones among them
    bool target = false;               ///< whether it gives a target
};

/// Write the query a frame is made from. The data's query is bound, not run.
/// @param con The connection `sql` is computed in.
/// @param sql A query, as `relation.sql_query()` gives one.
/// @param columns The features' names, in the frame's order.
/// @param target The target's name, or nothing.
/// @return It.
/// @throws core::UserError When a column is not in the data or its name fits
///         more than one, or DuckDB refuses the query.
/// @throws core::Error When DuckDB fails with an internal error.
/// @throws duckdb::InterruptException When the connection is interrupted.
[[nodiscard]] FrameQuery frame_query(duckdb::Connection &con, std::string_view sql,
                                     std::span<const std::string> columns,
                                     std::span<const std::string> target);

/// Run a frame's query to its end: what of the hand-over needs the connection.
/// No pandas or Polars code runs. The GIL must be held, on the session's
/// connection the run's lock (`RunLock`) too, and the connection's own lock
/// not: duckdb-python takes both itself.
/// @param con The connection, a `duckdb.DuckDBPyConnection`: the session's, or
///        one of the caller's own.
/// @param query The query.
/// @param form "pandas", "polars" or "arrow".
/// @param fixes What the user may do when DuckDB runs out of memory, as
///        `query::refuse` takes it.
/// @return The rows, held: duckdb-python's result for pandas, a
///         `pyarrow.Table` for the others.
/// @throws core::UserError When DuckDB fails while it runs or runs out of
///         memory.
/// @throws core::Error When DuckDB fails with an internal error.
/// @throws nanobind::python_error The user's interrupt, as Python raised it.
[[nodiscard]] nanobind::object
frame_rows(const nanobind::object &con, const FrameQuery &query, std::string_view form,
           std::span<const std::string_view> fixes = query::memory_fixes);

/// A frame's features and its target, null without one.
struct Framed {
    nanobind::object features;
    nanobind::object target;
};

/// Make the frame and the target's series of the rows held, text as
/// categories. The GIL must be held and no lock: pandas' and Polars' Python
/// runs.
/// @param rows What `frame_rows` gave, dropped once it is converted.
/// @param query The query they came from.
/// @param form "pandas", "polars" or "arrow".
/// @param named What the target's series is called, as a refusal calls it.
/// @param categories As `as_categories` takes them.
/// @return Them.
/// @throws core::UserError When the target is missing (a SQL NULL; a NaN is a
///         value) in a row.
/// @throws nanobind::python_error What DuckDB's converter or the library
///         raises.
[[nodiscard]] Framed frame_of(nanobind::object rows, const FrameQuery &query, std::string_view form,
                              const std::string &named, const nanobind::dict &categories);

/// Refuse a failure of DuckDB's that reached Python by the rule of the
/// engine's own (`query::refuse`); anything that is not one returns: the
/// user's interrupt, a connection busy or closed under the call, another
/// library's error. No connection is touched: duckdb-python ended the failed
/// query, and another thread's may run on it by now. The GIL must be held.
/// @param error The error.
/// @param fixes What the user may do when DuckDB ran out of memory.
/// @throws core::UserError When DuckDB failed or ran out of memory.
/// @throws core::Error When it is DuckDB's internal error.
void refuse_duckdbs(const nanobind::python_error &error,
                    std::span<const std::string_view> fixes = query::memory_fixes);

} // namespace sq::bindings
