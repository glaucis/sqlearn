/// @file
/// What a model's method returned, read as answers DuckDB can keep (spec §4.4
/// of docs/specs/native-engine-g4-hand-overs.md): a numeric or boolean array
/// through its buffer, anything else through numpy when it is installed, or as
/// Python values.
#pragma once

// It declares duckdb-python's connection.
#include "bindings/session.hpp" // IWYU pragma: keep

#include <nanobind/nanobind.h>

#include <cstddef>
#include <memory>
#include <string>
#include <vector>

namespace sq::bindings {

/// A model's method, as the reading of its answers needs it.
struct Method {
    std::string name;           ///< "predict" or "predict_proba"
    std::string shown;          ///< as a refusal names it: `LogisticRegression.predict`
    bool probabilities = false; ///< whether it gives a row of them a row, not one value
};

/// A batch's answers, registered under a name DuckDB's queries read.
struct Answers {
    /// The registration, a `duckdb::SourceHandle`. Dropped, the name is forgotten and the model's
    /// object let go.
    std::shared_ptr<const void> source;
    /// The answers as SQL names them after FROM: a column an output.
    std::string from;
    /// Their columns: `prediction`, or one a class.
    std::vector<std::string> outputs;
};

/// Read what a model's method returned. The GIL must be held, and no lock: the
/// model's own Python runs. DuckDB may read the model's memory until the
/// answers are kept, so they are before the model is called again.
/// @param returned It.
/// @param rows The rows the method was given.
/// @param method The method.
/// @param registrar A connection to register it on, in no query: a cursor, not
///        the one being read.
/// @return The answers, a NaN, a None or a masked value missing.
/// @throws nanobind::python_error `WrongShapeError` when it is not one answer a
///         row; or what the model's own objects, or numpy, raise.
/// @throws core::UserError When it cannot be read.
[[nodiscard]] Answers answers_of(const nanobind::object &returned, std::size_t rows,
                                 const Method &method, duckdb::DuckDBPyConnection &registrar);

/// Refuse a batch with another number of classes than the ones before it.
/// @param method The method.
/// @param earlier The classes of the batches before.
/// @param later The classes of this one.
/// @throws nanobind::python_error `WrongShapeError`, when they differ.
void check_classes(const Method &method, std::size_t earlier, std::size_t later);

/// Add `WrongShapeError` to the module: a `SqlearnError` the search tells apart.
/// @param m The _native module.
void add_answers(nanobind::module_ &m);

} // namespace sq::bindings
