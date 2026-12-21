/// @file
/// Predicting in batches (spec §4.4 and §4.7 of
/// docs/specs/native-engine-g4-hand-overs.md): a trained model of another
/// library given a query's rows a batch at a time, its answers kept in DuckDB
/// and handed back as a lazy relation in the rows' order.
#pragma once

#include "bindings/owned_table.hpp"

#include <nanobind/nanobind.h>

#include <memory>
#include <string>
#include <vector>

namespace sq::bindings {

/// Columns handed back before the predictions: a table of their own, `c0`,
/// `c1` and on beside the rows' numbers, and the names they are given.
struct FrontColumns {
    std::shared_ptr<OwnedTable> table; ///< null for none
    std::vector<std::string> names;
};

/// A model's predictions, kept in a table of sqlearn's private database: the
/// row's number in `__sqlearn_row` (`feed::row_column`), then the outputs. The
/// table is dropped once this and every relation of it are gone, a view made
/// over one included. Made, used and dropped with the GIL held.
class Predicted {
public:
    /// Hold the predictions made.
    /// @param con The connection they were made on, a
    ///        `duckdb.DuckDBPyConnection`; its relations are of it.
    /// @param table Their table.
    /// @param outputs Its columns but the numbers.
    /// @param front What is handed back before them.
    Predicted(nanobind::object con, std::shared_ptr<OwnedTable> table,
              std::vector<std::string> outputs, FrontColumns front);
    Predicted(const Predicted &) = delete;
    Predicted(Predicted &&) = delete;
    Predicted &operator=(const Predicted &) = delete;
    Predicted &operator=(Predicted &&) = delete;
    ~Predicted();

    /// @return The table's qualified name, each part quoted.
    [[nodiscard]] const std::string &table() const noexcept { return table_->name(); }
    /// @return The predictions' columns.
    [[nodiscard]] const std::vector<std::string> &outputs() const noexcept { return outputs_; }

    /// Return the predictions as a lazy relation, a row a row predicted, sorted
    /// by their numbers, which it does not hold.
    /// @return A `duckdb.DuckDBPyRelation`. It keeps the table, as does what
    ///         is derived from it.
    /// @throws core::UserError When the connection is busy.
    [[nodiscard]] nanobind::object relation() const;

private:
    nanobind::object con_;
    std::shared_ptr<OwnedTable> table_;
    std::vector<std::string> outputs_;
    FrontColumns front_;
};

/// Add `_predict_into` and `_predict`, the private seams of the search and the
/// pipeline, and `_live_predictions`, their leak check's hook, to the module.
/// @param m The _native module.
void add_predict(nanobind::module_ &m);

} // namespace sq::bindings
