/// @file
/// sqlearn_eigh, sqlearn_cholesky, sqlearn_solve and sqlearn_inv: DuckDB
/// scalar functions, each row's matrix copied once from its LIST of rows
/// into a column-major block, its shape checked first, decomposed by the
/// linalg group on LAPACK, and written back as rows. The block is DuckDB's
/// buffer allocator's, counted against memory_limit, one a call, grown when
/// a row needs more; the workspace LAPACK asks for is asked once a width,
/// and a width whose block cannot fit in memory_limit is refused before it
/// is taken, at bind when the width is known then. A constant matrix (every
/// argument a constant) is answered once a chunk, as a constant: DuckDB's
/// executor passes such a function one row and makes its answer the
/// constant (execute_function.cpp, SetConstantArgumentCardinality), so
/// nothing here repeats it (docs/specs/native-engine-phase-3a.md §4.1,
/// §4.3).
#include "linalg_functions.hpp"

#include "messages.hpp"

#include "core/error.hpp"
#include "linalg/cholesky.hpp"
#include "linalg/eigh.hpp"
#include "linalg/matrix.hpp"
#include "linalg/solve.hpp"
#include "raw/blas.hpp"
#include "raw/borrowed.hpp"

#include "duckdb/common/allocator.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/exception/binder_exception.hpp"
#include "duckdb/common/identifier.hpp"
// GetTypeId, which Values<double>() instantiates: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include "duckdb/common/type_util.hpp" // IWYU pragma: keep
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/types/vector.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/common/vector/list_vector.hpp"
#include "duckdb/common/vector/vector_iterator.hpp"
#include "duckdb/common/vector/vector_writer.hpp"
#include "duckdb/execution/expression_executor_state.hpp"
#include "duckdb/function/function.hpp"
#include "duckdb/function/scalar_function.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/extension/extension_loader.hpp"
#include "duckdb/planner/expression.hpp"
#include "duckdb/planner/expression/bound_cast_expression.hpp"
#include "duckdb/planner/expression/bound_constant_expression.hpp"
#include "duckdb/planner/expression/bound_function_expression.hpp"
#include "duckdb/storage/buffer_manager.hpp"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <format>
#include <functional>
#include <map>
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>

namespace sq::extension {

namespace {

/// The functions' names, which their messages begin with.
constexpr std::string_view eigh_name = "sqlearn_eigh";
constexpr std::string_view cholesky_name = "sqlearn_cholesky";
constexpr std::string_view solve_name = "sqlearn_solve";
constexpr std::string_view inv_name = "sqlearn_inv";

/// A DOUBLE[] as DuckDB's writers name it.
using Doubles = duckdb::VectorListType<double>;
/// A DOUBLE[][] as DuckDB's writers name it: a list of rows.
using Rows = duckdb::VectorListType<Doubles>;

/// Return element i of `values`, the span's own bounds check on it.
/// @param values The values.
/// @param i The element's place.
/// @return The element.
template <class T> T &at(std::span<T> values, std::size_t i) {
    return values.subspan(i, 1).front();
}

/// Return `n` with its noun: "1 value", "3 values".
/// @param n How many.
/// @param noun The noun, singular; its plural adds an s.
/// @return The words.
std::string counted(std::size_t n, std::string_view noun) {
    return std::format("{} {}{}", n, noun, n == 1 ? "" : "s");
}

/// Run `body`, a matrix the linalg group refuses (sqlearn's error, its
/// message already beginning with the function's name) reaching the user as
/// DuckDB's InvalidInputException, which stops the query and leaves the
/// database as it was; a broken precondition, a bug of sqlearn's, still
/// reaches it as guarded's InternalException.
/// @param function The function's name.
/// @param body What to run.
template <class Body> void refusing(std::string_view function, Body &&body) {
    guarded(function, [&body] {
        try {
            std::forward<Body>(body)();
        } catch (const core::PreconditionError &) {
            throw;
        } catch (const core::Error &e) {
            throw duckdb::InvalidInputException(
                std::format("{}\nWhy: {}\nFix: {}", e.what(), e.why(), e.fix()));
        }
    });
}

// ---- Bind: the arguments' types -------------------------------------------

/// Return whether `type` is a list: a LIST, or an ARRAY, which DuckDB casts
/// to one.
/// @param type The type.
/// @return Whether it is.
bool is_list(const duckdb::LogicalType &type) {
    return type.id() == duckdb::LogicalTypeId::LIST || type.id() == duckdb::LogicalTypeId::ARRAY;
}

/// Return the type of a list's elements.
/// @param type A list (is_list).
/// @return Its elements' type.
const duckdb::LogicalType &element_of(const duckdb::LogicalType &type) {
    return type.id() == duckdb::LogicalTypeId::LIST ? duckdb::ListType::GetChildType(type)
                                                    : duckdb::ArrayType::GetChildType(type);
}

/// Return whether `type` is not known yet: a NULL literal, or a prepared
/// statement's parameter, which DuckDB casts to what the function takes.
/// @param type The type.
/// @return Whether it is.
bool is_unknown(const duckdb::LogicalType &type) {
    return type.id() == duckdb::LogicalTypeId::SQLNULL ||
           type.id() == duckdb::LogicalTypeId::UNKNOWN;
}

/// Return whether `type` is a number, computed as DOUBLE, or a NULL.
/// @param type The type.
/// @return Whether it is.
bool is_number(const duckdb::LogicalType &type) {
    return type.IsNumeric() || type.id() == duckdb::LogicalTypeId::INTEGER_LITERAL ||
           type.id() == duckdb::LogicalTypeId::SQLNULL;
}

/// Return whether `type` is a list of numbers: one right-hand side. An empty
/// list's type (a list of NULL) is one.
/// @param type The type.
/// @return Whether it is.
bool is_numbers(const duckdb::LogicalType &type) {
    return is_unknown(type) || (is_list(type) && is_number(element_of(type)));
}

/// Return whether `type` is a list of lists of numbers: a matrix of its rows.
/// An empty list's type (a list of NULL) is one.
/// @param type The type.
/// @return Whether it is.
bool is_rows(const duckdb::LogicalType &type) {
    if (is_unknown(type)) {
        return true;
    }
    if (!is_list(type)) {
        return false;
    }
    const auto &row = element_of(type);
    return row.id() == duckdb::LogicalTypeId::SQLNULL ||
           (is_list(row) && is_number(element_of(row)));
}

/// Return DOUBLE[].
/// @return The type.
duckdb::LogicalType doubles_type() {
    return duckdb::LogicalType::LIST(duckdb::LogicalType::DOUBLE);
}

/// Return DOUBLE[][], a matrix of its rows.
/// @return The type.
duckdb::LogicalType rows_type() {
    return duckdb::LogicalType::LIST(doubles_type());
}

/// Refuse a matrix argument that is not a list of lists of numbers.
/// @param function The function's name.
/// @param type The argument's type.
/// @throws duckdb::BinderException when it is not.
void require_rows(std::string_view function, const duckdb::LogicalType &type) {
    if (is_rows(type)) {
        return;
    }
    throw duckdb::BinderException(message(
        function, std::format("the matrix is {}, not a list of lists of numbers", type.ToString()),
        "a matrix here is a DOUBLE[][], a list of its rows, each a list of its values, as "
        "sqlearn_gram's xtx is; any numeric type is computed as DOUBLE",
        std::format("pass a list of rows of numbers, as {}([[2.0, 1.0], [1.0, 2.0]])", function)));
}

/// Return whether solve's b is a matrix of right-hand sides (each row one)
/// rather than one, refusing a b that is neither.
/// @param type b's type.
/// @return Whether b is a list of lists.
/// @throws duckdb::BinderException when b is neither.
bool b_is_rows(const duckdb::LogicalType &type) {
    if (is_numbers(type)) {
        return false;
    }
    if (is_rows(type)) {
        return true;
    }
    throw duckdb::BinderException(message(
        solve_name,
        std::format("b is {}, not a list of numbers or a list of lists of numbers",
                    type.ToString()),
        "b is one right-hand side (DOUBLE[]), or a list of them, each a row (DOUBLE[][]); any "
        "numeric type is computed as DOUBLE",
        "pass b as a list of numbers, as sqlearn_solve([[2.0, 0.0], [0.0, 4.0]], [2.0, 4.0]), or "
        "a list of such lists"));
}

/// The result of sqlearn_solve: x of b's shape, and the rcond.
/// @param rows Whether b is a list of right-hand sides.
/// @return STRUCT(x DOUBLE[] or DOUBLE[][], rcond DOUBLE).
duckdb::LogicalType solve_type(bool rows) {
    duckdb::child_list_t<duckdb::LogicalType> parts;
    parts.emplace_back("x", rows ? rows_type() : doubles_type());
    parts.emplace_back("rcond", duckdb::LogicalType::DOUBLE);
    return duckdb::LogicalType::STRUCT(std::move(parts));
}

/// Return whether b's bound type (resolve_solve's cast) is a list of
/// right-hand sides, DOUBLE[][], rather than one.
/// @param type b's bound type.
/// @return Whether it is.
bool b_is_bound_rows(const duckdb::LogicalType &type) {
    return type.id() == duckdb::LogicalTypeId::LIST &&
           duckdb::ListType::GetChildType(type).id() == duckdb::LogicalTypeId::LIST;
}

/// The types of eigh, cholesky and inv, resolved before the bind (DuckDB
/// casts each argument to what the bound function takes, which only this
/// callback may change): the matrix a list of lists of numbers, cast to
/// DOUBLE[][].
/// @tparam Name The function's name.
/// @param input The call's argument types and its bound function.
/// @throws duckdb::BinderException when the matrix is not one.
template <const std::string_view *Name>
void resolve_matrix(duckdb::ResolveScalarFunctionTypesInput &input) {
    require_rows(*Name, input.GetArgumentType(0));
    input.GetBoundFunction().GetArguments().at(0) = rows_type();
}

/// sqlearn_solve's types: the matrix as resolve_matrix's, b a list of
/// numbers or a list of them, and the result's x of b's shape.
/// @param input The call's argument types and its bound function.
/// @throws duckdb::BinderException when the matrix or b is not one.
void resolve_solve(duckdb::ResolveScalarFunctionTypesInput &input) {
    require_rows(solve_name, input.GetArgumentType(0));
    const bool rows = b_is_rows(input.GetArgumentType(1));
    auto &function = input.GetBoundFunction();
    function.GetArguments().at(0) = rows_type();
    function.GetArguments().at(1) = rows ? rows_type() : doubles_type();
    function.SetReturnType(solve_type(rows));
}

// ---- Execute: reading the rows ---------------------------------------------

/// One vector's values and their validity, flat, constant or dictionary
/// alike (DuckDB's unified format, under its iterators).
/// @tparam T The values' type.
template <class T> class Column {
public:
    /// Read `vector`, which outlives this.
    /// @param vector The vector.
    explicit Column(const duckdb::Vector &vector)
        : values_(vector.Values<T>()), validity_(vector) {}

    /// Return the value at `i`, or none for NULL.
    /// @param i Its place.
    /// @return The value.
    [[nodiscard]] std::optional<T> at(std::size_t i) const {
        if (validity_.CanHaveNull() && !validity_.IsValid(i)) {
            return std::nullopt;
        }
        return values_.GetValueUnsafe(i);
    }

    /// Return the value at `i`, which an earlier at() found not NULL.
    /// @param i Its place.
    /// @return The value.
    [[nodiscard]] T known(std::size_t i) const { return values_.GetValueUnsafe(i); }

private:
    duckdb::VectorIterator<T> values_;
    duckdb::VectorValidityIterator validity_;
};

/// A column of DOUBLE[]: each row's list, and the values under the lists.
class Lists {
public:
    /// Read `column`, a DOUBLE[] vector, which outlives this.
    /// @param column The column.
    explicit Lists(const duckdb::Vector &column)
        : lists_(column), values_(duckdb::ListVector::GetChild(column)) {}

    /// Return the lists: each entry where its values start, and how many.
    /// @return Them.
    [[nodiscard]] const Column<duckdb::list_entry_t> &lists() const { return lists_; }

    /// Return the values under the lists, at an entry's offset plus an index.
    /// @return Them.
    [[nodiscard]] const Column<double> &values() const { return values_; }

private:
    Column<duckdb::list_entry_t> lists_;
    Column<double> values_;
};

/// A column of DOUBLE[][]: each row's list of lists, and the lists under it.
class ListsOfLists {
public:
    /// Read `column`, a DOUBLE[][] vector, which outlives this.
    /// @param column The column.
    explicit ListsOfLists(const duckdb::Vector &column)
        : outer_(column), inner_(duckdb::ListVector::GetChild(column)) {}

    /// Return the outer lists, a row each: where its lists start, and how
    /// many.
    /// @return Them.
    [[nodiscard]] const Column<duckdb::list_entry_t> &outer() const { return outer_; }

    /// Return the lists under the outer ones.
    /// @return Them.
    [[nodiscard]] const Lists &inner() const { return inner_; }

private:
    Column<duckdb::list_entry_t> outer_;
    Lists inner_;
};

/// Refuse a missing row or value of the matrix.
/// @param function The function's name.
/// @param what Which is missing, one sentence.
/// @return The exception, to throw.
duckdb::InvalidInputException missing(std::string_view function, std::string_view what) {
    return duckdb::InvalidInputException(
        message(function, what,
                "a decomposition of a matrix with a missing value has no meaning, and reading "
                "it as 0 would answer for another matrix",
                "find where the NULL comes from, and leave out or impute the rows that give it "
                "before the matrix is built (WHERE x IS NOT NULL)"));
}

/// Return the order of a row's matrix, checking its shape before any memory
/// is taken for it: not 0 × 0, each row there and p long (p the outer
/// list's length, so the matrix is square), at most max_columns columns,
/// and no NULL value. The width is checked once the matrix is square, so
/// its columns are counted as columns.
/// @param a The column of matrices.
/// @param rows The row's outer list.
/// @param function The function's name.
/// @return p.
/// @throws duckdb::InvalidInputException for a row or value refused.
/// @throws sq::core::Error for an order refused, which refusing turns into
///         DuckDB's InvalidInputException.
std::size_t require_shape(const ListsOfLists &a, const duckdb::list_entry_t &rows,
                          std::string_view function) {
    const std::size_t p = rows.length;
    if (p == 0) {
        linalg::require_order(p, function);
    }
    for (std::size_t r = 0; r < p; ++r) {
        const auto row = a.inner().lists().at(rows.offset + r);
        if (!row) {
            throw missing(function, std::format("row {} of the matrix is NULL", r + 1));
        }
        if (row->length != p) {
            throw duckdb::InvalidInputException(message(
                function,
                std::format("row {} of the matrix has {}, and the matrix has {}", r + 1,
                            counted(row->length, "value"), counted(p, "row")),
                "a matrix here is square: p rows (the outer list's length), each a list of p "
                "values, as sqlearn_gram's xtx is",
                "pass p rows of p values each; check how the rows are built (len(a) = p, and "
                "len(a[i]) = p for every row)"));
        }
    }
    linalg::require_order(p, function);
    for (std::size_t r = 0; r < p; ++r) {
        const auto row = a.inner().lists().known(rows.offset + r);
        for (std::size_t c = 0; c < p; ++c) {
            if (!a.inner().values().at(row.offset + c)) {
                throw missing(function, std::format("the matrix has a NULL at row {}, column {}",
                                                    r + 1, c + 1));
            }
        }
    }
    return p;
}

/// Copy a matrix's rows, which require_shape passed, into `out`,
/// column-major: the user's row r, column c at c · p + r, so the linalg
/// group's messages name the user's rows and columns.
/// @param a The column of matrices.
/// @param rows The row's outer list, of p rows.
/// @param out p² doubles.
void read_matrix(const ListsOfLists &a, const duckdb::list_entry_t &rows, std::span<double> out) {
    const std::size_t p = rows.length;
    for (std::size_t r = 0; r < p; ++r) {
        const auto row = a.inner().lists().known(rows.offset + r);
        for (std::size_t c = 0; c < p; ++c) {
            at(out, (c * p) + r) = a.inner().values().known(row.offset + c);
        }
    }
}

/// Refuse b: a missing right-hand side or value.
/// @param what Which is missing, one sentence.
/// @return The exception, to throw.
duckdb::InvalidInputException missing_b(std::string_view what) {
    return duckdb::InvalidInputException(
        message(solve_name, what,
                "x solves A x = b: with a value of b missing there is nothing to solve, and "
                "reading it as 0 would answer for another b",
                "pass b whole, or leave out the rows whose b is NULL or holds one (WHERE b IS "
                "NOT NULL)"));
}

/// Refuse a right-hand side that is not p long.
/// @param which "b", or "right-hand side k of b".
/// @param length Its values.
/// @param p The matrix's rows.
/// @return The exception, to throw.
duckdb::InvalidInputException wrong_length(std::string_view which, std::size_t length,
                                           std::size_t p) {
    return duckdb::InvalidInputException(
        message(solve_name,
                std::format("{} has {}, and the matrix has {}", which, counted(length, "value"),
                            counted(p, "row")),
                "x solves A x = b, so each right-hand side holds one value for each row of the "
                "matrix",
                "pass right-hand sides of p values, one for each row of the matrix"));
}

/// Refuse a right-hand side with a NULL value, before any memory is taken
/// for it.
/// @param values The values under the lists.
/// @param list The right-hand side's list.
/// @param where "" for a single b, or "right-hand side k, " for one of many.
/// @throws duckdb::InvalidInputException for a NULL.
void require_values(const Lists &values, const duckdb::list_entry_t &list, std::string_view where) {
    for (std::size_t i = 0; i < list.length; ++i) {
        if (!values.values().at(list.offset + i)) {
            throw missing_b(std::format("b has a NULL at {}value {}", where, i + 1));
        }
    }
}

/// Copy one right-hand side's values into `out`, refusing a NULL, a NaN or
/// an infinite value.
/// @param values The values under the lists.
/// @param list The right-hand side's list, p long.
/// @param out p doubles.
/// @param where "" for a single b, or "right-hand side k, " for one of many.
/// @throws duckdb::InvalidInputException for a value refused.
void read_rhs(const Lists &values, const duckdb::list_entry_t &list, std::span<double> out,
              std::string_view where) {
    for (std::size_t i = 0; i < list.length; ++i) {
        const auto value = values.values().at(list.offset + i);
        const auto place = std::format("{}value {}", where, i + 1);
        if (!value) {
            throw missing_b(std::format("b has a NULL at {}", place));
        }
        if (!std::isfinite(*value)) {
            throw duckdb::InvalidInputException(message(
                solve_name,
                std::format("b has {} at {}", std::isnan(*value) ? "a NaN" : "an infinite value",
                            place),
                "a solution for a b with a value that is not finite has no meaning: LAPACK's "
                "answer would be NaN throughout",
                "find where the value comes from (a division by zero, an overflow) and leave out "
                "or replace it before b is built (WHERE isfinite(x))"));
        }
        at(out, i) = *value;
    }
}

/// b as one right-hand side, a DOUBLE[].
class OneB {
public:
    /// The writer of x, of b's shape.
    using Shape = Doubles;

    /// Read `column`, b's vector.
    /// @param column The column.
    explicit OneB(const duckdb::Vector &column) : b_(column) {}

    /// Return how many right-hand sides row `row` holds: one, or none for a
    /// NULL b, whose answer is NULL; refusing one not p long.
    /// @param row The row.
    /// @param p The matrix's rows.
    /// @return 1, or none.
    [[nodiscard]] std::optional<std::size_t> count(std::size_t row, std::size_t p) const {
        const auto list = b_.lists().at(row);
        if (!list) {
            return std::nullopt;
        }
        if (list->length != p) {
            throw wrong_length("b", list->length, p);
        }
        require_values(b_, *list, "");
        return 1;
    }

    /// Copy row `row`'s b, which count passed, into `out`.
    /// @param row The row.
    /// @param out p doubles.
    void read(std::size_t row, std::span<double> out) const {
        read_rhs(b_, b_.lists().known(row), out, "");
    }

    /// Write x.
    /// @param out x's writer.
    /// @param x p doubles.
    /// @param p The matrix's rows.
    static void write(duckdb::VectorWriter<Shape> &out, std::span<const double> x, std::size_t p);

private:
    Lists b_;
};

/// b as a list of right-hand sides, each a row, a DOUBLE[][].
class ManyB {
public:
    /// The writer of x, of b's shape.
    using Shape = Rows;

    /// Read `column`, b's vector.
    /// @param column The column.
    explicit ManyB(const duckdb::Vector &column) : b_(column) {}

    /// Return how many right-hand sides row `row` holds, or none for a NULL
    /// b, whose answer is NULL; refusing a b of none, a NULL one and one not
    /// p long.
    /// @param row The row.
    /// @param p The matrix's rows.
    /// @return At least 1, or none.
    [[nodiscard]] std::optional<std::size_t> count(std::size_t row, std::size_t p) const {
        const auto outer = b_.outer().at(row);
        if (!outer) {
            return std::nullopt;
        }
        if (outer->length == 0) {
            throw duckdb::InvalidInputException(message(
                solve_name, "b has no right-hand side",
                "b's rows are the right-hand sides, each solved for, and it has none",
                "pass at least one right-hand side, as [[2.0, 4.0]], or a single b, as [2.0, "
                "4.0]"));
        }
        for (std::size_t k = 0; k < outer->length; ++k) {
            const auto rhs = b_.inner().lists().at(outer->offset + k);
            const auto which = std::format("right-hand side {} of b", k + 1);
            if (!rhs) {
                throw missing_b(std::format("{} is NULL", which));
            }
            if (rhs->length != p) {
                throw wrong_length(which, rhs->length, p);
            }
            require_values(b_.inner(), *rhs, std::format("right-hand side {}, ", k + 1));
        }
        return outer->length;
    }

    /// Copy row `row`'s right-hand sides, which count passed, into `out`,
    /// right-hand side k at [k · p, k · p + p).
    /// @param row The row.
    /// @param out p · count doubles.
    void read(std::size_t row, std::span<double> out) const {
        const auto outer = b_.outer().known(row);
        for (std::size_t k = 0; k < outer.length; ++k) {
            const auto rhs = b_.inner().lists().known(outer.offset + k);
            read_rhs(b_.inner(), rhs, out.subspan(k * rhs.length, rhs.length),
                     std::format("right-hand side {}, ", k + 1));
        }
    }

    /// Write x.
    /// @param out x's writer.
    /// @param x p · rhs doubles, solution k at [k · p, k · p + p).
    /// @param p The matrix's rows.
    static void write(duckdb::VectorWriter<Shape> &out, std::span<const double> x, std::size_t p);

private:
    ListsOfLists b_;
};

// ---- The memory -----------------------------------------------------------

/// What one of the four functions needs for a matrix: its name, LAPACK's
/// workspace, and its own doubles in the block beside it (the matrix's copy
/// and the answer's).
struct Kind {
    /// The function's name.
    std::string_view name;
    /// LAPACK's workspace, by the matrix's order and the right-hand sides
    /// (unused but by solve).
    linalg::ScratchSize (*scratch)(std::size_t order, std::size_t rhs);
    /// The function's own doubles, by the same.
    std::size_t (*own)(std::size_t order, std::size_t rhs);
};

/// eigh: the copy, the values and the vectors.
constexpr Kind eigh_kind{
    .name = eigh_name,
    .scratch = [](std::size_t p, std::size_t) { return linalg::eigh_scratch(p); },
    .own = [](std::size_t p, std::size_t) { return (2 * p * p) + p; }};
/// cholesky: the copy and L.
constexpr Kind cholesky_kind{
    .name = cholesky_name,
    .scratch = [](std::size_t p, std::size_t) { return linalg::cholesky_scratch(p); },
    .own = [](std::size_t p, std::size_t) { return 2 * p * p; }};
/// solve: the copy, b and x.
constexpr Kind solve_kind{
    .name = solve_name,
    .scratch = [](std::size_t p, std::size_t rhs) { return linalg::solve_scratch(p, rhs); },
    .own = [](std::size_t p, std::size_t rhs) { return (p * p) + (2 * p * rhs); }};
/// inv: the copy and the inverse.
constexpr Kind inv_kind{
    .name = inv_name,
    .scratch = [](std::size_t p, std::size_t) { return linalg::inv_scratch(p); },
    .own = [](std::size_t p, std::size_t) { return 2 * p * p; }};

/// Return the block a call of `kind` takes for a matrix of order `p` and
/// `rhs` right-hand sides: its own doubles, then LAPACK's workspace.
/// @param kind The function.
/// @param p The matrix's order.
/// @param rhs The right-hand sides.
/// @return The doubles and ints.
linalg::ScratchSize need_of(const Kind &kind, std::size_t p, std::size_t rhs) {
    const auto scratch = kind.scratch(p, rhs);
    return {.doubles = kind.own(p, rhs) + scratch.doubles, .ints = scratch.ints};
}

/// Return the bytes of `need`, as Workspace takes them.
/// @param need The doubles and ints.
/// @return The bytes.
std::uint64_t bytes_of(linalg::ScratchSize need) {
    return (std::uint64_t{need.doubles} * sizeof(double)) +
           (std::uint64_t{need.ints} * sizeof(int));
}

/// Return DuckDB's memory_limit, in bytes; an unlimited one the largest
/// count, which nothing passes.
/// @param context The client's context.
/// @return The bytes.
std::uint64_t memory_limit(duckdb::ClientContext &context) {
    return duckdb::BufferManager::GetBufferManager(context).GetMaxMemory();
}

/// Return the message of a block that cannot fit in memory_limit: what, then
/// Why: the least and the limit, then Fix: a larger limit. The least is a
/// lower bound of what the call holds, never an estimate of the whole: a
/// call within it may still be stopped by DuckDB at the limit, with DuckDB's
/// own error.
/// @param kind The function.
/// @param p The matrix's order.
/// @param need The block's bytes.
/// @param limit memory_limit.
/// @return The message.
std::string too_large(const Kind &kind, std::size_t p, std::uint64_t need, std::uint64_t limit) {
    const auto least = shown_bytes(need, true);
    return message(
        kind.name, std::format("a {} × {} matrix cannot fit in memory_limit", p, p),
        std::format("its working memory (the matrix's copy, the answer and LAPACK's workspace) is "
                    "at least about {} on one thread; memory_limit is {}",
                    least, shown_bytes(limit, false)),
        std::format("SET memory_limit to more than {} (the query needs more than this least: its "
                    "other operators, and more threads on more rows), or decompose fewer columns",
                    least));
}

/// The working memory of one call of a function: one block from DuckDB's
/// buffer allocator, which counts it against memory_limit, grown when a row
/// needs more than it holds, given back with this (an exception's too). A
/// block that cannot fit in memory_limit is refused before it is asked for.
class Workspace {
public:
    /// Take memory for `kind` from the context's buffer allocator; the
    /// context outlives this.
    /// @param kind The function.
    /// @param context The client's context: its buffer manager.
    Workspace(const Kind &kind, duckdb::ClientContext &context)
        : kind_(std::cref(kind)),
          allocator_(
              std::ref(duckdb::BufferManager::GetBufferManager(context).GetBufferAllocator())),
          limit_(memory_limit(context)) {}

    /// Return the block for a matrix of order `p` and `rhs` right-hand sides:
    /// the function's own doubles, then LAPACK's workspace, its doubles then
    /// its ints, valid until the next call. LAPACK is asked once a width.
    /// @param p The matrix's order.
    /// @param rhs The right-hand sides.
    /// @return The doubles and the ints, their contents what they were.
    /// @throws duckdb::OutOfMemoryException when the block cannot fit in
    ///         memory_limit.
    linalg::Scratch take(std::size_t p, std::size_t rhs) {
        const auto need = need_at(p, rhs);
        const auto bytes = bytes_of(need);
        if (bytes > limit_) {
            throw duckdb::OutOfMemoryException(too_large(kind_.get(), p, bytes, limit_));
        }
        if (bytes > bytes_) {
            // The old block first: the two are never held together.
            block_.Reset();
            bytes_ = 0;
            block_ = allocator_.get().Allocate(bytes);
            bytes_ = bytes;
        }
        const auto memory = raw::borrow(block_.get(), bytes);
        return {.doubles = raw::borrow_doubles(memory.data(), need.doubles),
                .ints = raw::borrow_ints(memory.subspan(need.doubles * sizeof(double)).data(),
                                         need.ints)};
    }

private:
    /// Return the need for `p` and `rhs`, asked the first time.
    /// @param p The matrix's order.
    /// @param rhs The right-hand sides.
    /// @return The doubles and ints.
    linalg::ScratchSize need_at(std::size_t p, std::size_t rhs) {
        const auto key = std::pair(p, rhs);
        const auto known = needs_.find(key);
        if (known != needs_.end()) {
            return known->second;
        }
        const auto need = need_of(kind_.get(), p, rhs);
        needs_.emplace(key, need);
        return need;
    }

    std::reference_wrapper<const Kind> kind_;
    std::reference_wrapper<duckdb::Allocator> allocator_;
    std::uint64_t limit_;
    duckdb::AllocatedData block_;
    std::size_t bytes_ = 0;
    std::map<std::pair<std::size_t, std::size_t>, linalg::ScratchSize> needs_;
};

/// The doubles of a block, handed out in order.
class Carve {
public:
    /// Hand out `memory`.
    /// @param memory The doubles.
    explicit Carve(std::span<double> memory) : rest_(memory) {}

    /// Return the next `n` doubles.
    /// @param n How many.
    /// @return Them.
    std::span<double> next(std::size_t n) {
        const auto taken = rest_.first(n);
        rest_ = rest_.subspan(n);
        return taken;
    }

    /// Return the doubles not handed out.
    /// @return Them.
    [[nodiscard]] std::span<double> rest() const { return rest_; }

private:
    std::span<double> rest_;
};

// ---- Execute: writing the results -----------------------------------------

/// Write `values` as one list.
/// @param out The list's writer.
/// @param values The values.
void write_list(duckdb::VectorWriter<Doubles> &out, std::span<const double> values) {
    auto list = out.WriteList(values.size());
    for (const double value : values) {
        list.child_writer.WriteValue(value);
    }
}

/// Write `values` as a list of lists of `width`, the k-th from
/// [k · width, k · width + width): eigh's vectors, solve's x.
/// @param out The writer.
/// @param values The values, a multiple of width.
/// @param width Each list's values.
void write_chunks(duckdb::VectorWriter<Rows> &out, std::span<const double> values,
                  std::size_t width) {
    const auto lists = values.size() / width;
    auto range = out.WriteList(lists);
    for (std::size_t k = 0; k < lists; ++k) {
        write_list(range.child_writer, values.subspan(k * width, width));
    }
}

/// Write a column-major p × p matrix as its rows.
/// @param out The writer.
/// @param matrix p² values, entry (r, c) at c · p + r.
/// @param p Its order.
void write_rows(duckdb::VectorWriter<Rows> &out, std::span<const double> matrix, std::size_t p) {
    auto range = out.WriteList(p);
    for (std::size_t r = 0; r < p; ++r) {
        auto row = range.child_writer.WriteList(p);
        for (std::size_t c = 0; c < p; ++c) {
            row.child_writer.WriteValue(at(matrix, (c * p) + r));
        }
    }
}

void OneB::write(duckdb::VectorWriter<Shape> &out, std::span<const double> x, std::size_t p) {
    (void)p;
    write_list(out, x);
}

void ManyB::write(duckdb::VectorWriter<Shape> &out, std::span<const double> x, std::size_t p) {
    write_chunks(out, x, p);
}

// ---- Execute: the functions ----------------------------------------------

/// A matrix read from a row, which require_shape passed, into the block: its
/// view, checked finite.
/// @param a The column of matrices.
/// @param rows The row's outer list.
/// @param p Its order.
/// @param memory p² doubles.
/// @param function The function's name.
/// @return The matrix.
linalg::Square read_square(const ListsOfLists &a, const duckdb::list_entry_t &rows, std::size_t p,
                           std::span<double> memory, std::string_view function) {
    read_matrix(a, rows, memory);
    const linalg::Square matrix{.values = memory, .order = p};
    linalg::require_finite(matrix, function);
    return matrix;
}

/// sqlearn_eigh(a): STRUCT(values DOUBLE[], vectors DOUBLE[][]), the values
/// ascending as computed, vectors[k] the k-th eigenvector, its entry of
/// largest |·| positive.
/// @param args The matrices.
/// @param state Its context: the buffer manager and memory_limit.
/// @param result The answers, a row each.
void eigh_function(duckdb::DataChunk &args, duckdb::ExpressionState &state,
                   duckdb::Vector &result) {
    refusing(eigh_name, [&] {
        // Accelerate keeps the setting per thread, and DuckDB's threads are
        // the only parallelism (ADR 0063): cheap enough for every call.
        raw::single_threaded_blas();
        const ListsOfLists matrices(args.data.at(0));
        Workspace work(eigh_kind, state.GetContext());
        // A constant matrix is answered once: DuckDB 2.0.1 runs a function
        // whose arguments are all constants on one row and makes its answer
        // the constant (execute_function.cpp:260-283), which this relies on.
        const std::size_t count = args.size();
        duckdb::VectorWriter<duckdb::VectorStructType<Doubles, Rows>> out(result, count, 0);
        for (std::size_t row = 0; row < count; ++row) {
            const auto rows = matrices.outer().at(row);
            if (!rows) {
                out.WriteNull();
                continue;
            }
            const auto p = require_shape(matrices, *rows, eigh_name);
            const auto square = p * p;
            const auto memory = work.take(p, 0);
            Carve carve(memory.doubles);
            const auto matrix = read_square(matrices, *rows, p, carve.next(square), eigh_name);
            linalg::require_symmetric(matrix, eigh_name);
            const auto values = carve.next(p);
            const auto vectors = carve.next(square);
            linalg::eigh(matrix, values, vectors, {.doubles = carve.rest(), .ints = memory.ints});
            out.WriteValue([&](duckdb::VectorWriter<Doubles> &values_out,
                               duckdb::VectorWriter<Rows> &vectors_out) {
                write_list(values_out, values);
                write_chunks(vectors_out, vectors, p);
            });
        }
    });
}

/// sqlearn_cholesky(a): L, DOUBLE[][] of its rows, its upper triangle zeros.
/// @param args The matrices.
/// @param state Its context: the buffer manager and memory_limit.
/// @param result The answers, a row each.
void cholesky_function(duckdb::DataChunk &args, duckdb::ExpressionState &state,
                       duckdb::Vector &result) {
    refusing(cholesky_name, [&] {
        raw::single_threaded_blas();
        const ListsOfLists matrices(args.data.at(0));
        Workspace work(cholesky_kind, state.GetContext());
        // A constant matrix is answered once: DuckDB 2.0.1 runs a function
        // whose arguments are all constants on one row and makes its answer
        // the constant (execute_function.cpp:260-283), which this relies on.
        const std::size_t count = args.size();
        duckdb::VectorWriter<Rows> out(result, count, 0);
        for (std::size_t row = 0; row < count; ++row) {
            const auto rows = matrices.outer().at(row);
            if (!rows) {
                out.WriteNull();
                continue;
            }
            const auto p = require_shape(matrices, *rows, cholesky_name);
            const auto square = p * p;
            const auto memory = work.take(p, 0);
            Carve carve(memory.doubles);
            const auto matrix = read_square(matrices, *rows, p, carve.next(square), cholesky_name);
            linalg::require_symmetric(matrix, cholesky_name);
            const auto lower = carve.next(square);
            linalg::cholesky(matrix, lower, {.doubles = carve.rest(), .ints = memory.ints});
            write_rows(out, lower, p);
        }
    });
}

/// sqlearn_solve(a, b) for b of one shape: STRUCT(x, rcond DOUBLE), x of
/// b's shape, rcond the equilibrated matrix's (linalg/solve.hpp), not A's;
/// NULL for a NULL matrix or a NULL b.
/// @tparam B OneB or ManyB.
/// @param args The matrices and the b's.
/// @param state Its context: the buffer manager and memory_limit.
/// @param result The answers, a row each.
template <class B>
void solve_rows(duckdb::DataChunk &args, duckdb::ExpressionState &state, duckdb::Vector &result) {
    const ListsOfLists matrices(args.data.at(0));
    const B b(args.data.at(1));
    Workspace work(solve_kind, state.GetContext());
    // Constant a and b are answered once: DuckDB 2.0.1 runs a function
    // whose arguments are all constants on one row and makes its answer the
    // constant (execute_function.cpp:260-283), which this relies on. A
    // constant a beside a varying b is factored on each row.
    const std::size_t count = args.size();
    duckdb::VectorWriter<duckdb::VectorStructType<typename B::Shape, double>> out(result, count, 0);
    for (std::size_t row = 0; row < count; ++row) {
        const auto rows = matrices.outer().at(row);
        if (!rows) {
            out.WriteNull();
            continue;
        }
        const auto p = require_shape(matrices, *rows, solve_name);
        const auto rhs = b.count(row, p);
        if (!rhs) {
            out.WriteNull();
            continue;
        }
        const auto square = p * p;
        const auto memory = work.take(p, *rhs);
        Carve carve(memory.doubles);
        const auto matrix = read_square(matrices, *rows, p, carve.next(square), solve_name);
        const auto right = carve.next(p * *rhs);
        b.read(row, right);
        const auto x = carve.next(p * *rhs);
        const double rcond =
            linalg::solve(matrix, right, *rhs, x, {.doubles = carve.rest(), .ints = memory.ints});
        out.WriteValue([&](duckdb::VectorWriter<typename B::Shape> &x_out,
                           duckdb::VectorWriter<double> &rcond_out) {
            B::write(x_out, x, p);
            rcond_out.WriteValue(rcond);
        });
    }
}

/// sqlearn_solve(a, b): x with A x = b, of b's shape, and the rcond of the
/// equilibrated matrix.
/// @param args The matrices and the b's.
/// @param state Its context: the buffer manager and memory_limit.
/// @param result The answers, a row each.
void solve_function(duckdb::DataChunk &args, duckdb::ExpressionState &state,
                    duckdb::Vector &result) {
    refusing(solve_name, [&] {
        raw::single_threaded_blas();
        if (b_is_bound_rows(args.data.at(1).GetType())) {
            solve_rows<ManyB>(args, state, result);
        } else {
            solve_rows<OneB>(args, state, result);
        }
    });
}

/// sqlearn_inv(a): STRUCT(inv DOUBLE[][], rcond DOUBLE), rcond A's own.
/// @param args The matrices.
/// @param state Its context: the buffer manager and memory_limit.
/// @param result The answers, a row each.
void inv_function(duckdb::DataChunk &args, duckdb::ExpressionState &state, duckdb::Vector &result) {
    refusing(inv_name, [&] {
        raw::single_threaded_blas();
        const ListsOfLists matrices(args.data.at(0));
        Workspace work(inv_kind, state.GetContext());
        // A constant matrix is answered once: DuckDB 2.0.1 runs a function
        // whose arguments are all constants on one row and makes its answer
        // the constant (execute_function.cpp:260-283), which this relies on.
        const std::size_t count = args.size();
        duckdb::VectorWriter<duckdb::VectorStructType<Rows, double>> out(result, count, 0);
        for (std::size_t row = 0; row < count; ++row) {
            const auto rows = matrices.outer().at(row);
            if (!rows) {
                out.WriteNull();
                continue;
            }
            const auto p = require_shape(matrices, *rows, inv_name);
            const auto square = p * p;
            const auto memory = work.take(p, 0);
            Carve carve(memory.doubles);
            const auto matrix = read_square(matrices, *rows, p, carve.next(square), inv_name);
            const auto inverse = carve.next(square);
            const double rcond =
                linalg::inv(matrix, inverse, {.doubles = carve.rest(), .ints = memory.ints});
            out.WriteValue(
                [&](duckdb::VectorWriter<Rows> &inv_out, duckdb::VectorWriter<double> &rcond_out) {
                    write_rows(inv_out, inverse, p);
                    rcond_out.WriteValue(rcond);
                });
        }
    });
}

// ---- Bind: the memory a known width needs --------------------------------

/// Return `expression` under the casts DuckDB adds (to DOUBLE[][], DOUBLE[]).
/// @param expression An argument, which outlives the answer.
/// @return What is cast.
std::reference_wrapper<const duckdb::Expression> uncast(const duckdb::Expression &expression) {
    auto at = std::cref(expression);
    while (duckdb::BoundCastExpression::IsCast(at.get())) {
        at = std::cref(
            duckdb::BoundCastExpression::Child(at.get().Cast<duckdb::BoundFunctionExpression>()));
    }
    return at;
}

/// Return whether `expression` is a NULL constant, under its casts.
/// @param expression An argument.
/// @return Whether it is.
bool is_null_constant(const duckdb::Expression &expression) {
    const auto &e = uncast(expression).get();
    return e.GetExpressionClass() == duckdb::ExpressionClass::BOUND_CONSTANT &&
           e.Cast<duckdb::BoundConstantExpression>().GetValue().IsNull();
}

/// Return the arguments of a list literal (list_value), under its casts.
/// @param expression An argument.
/// @return Them, or none when it is not one.
std::optional<std::reference_wrapper<const duckdb::vector<duckdb::unique_ptr<duckdb::Expression>>>>
literal_items(const duckdb::Expression &expression) {
    const auto &e = uncast(expression).get();
    if (e.GetExpressionClass() != duckdb::ExpressionClass::BOUND_FUNCTION) {
        return std::nullopt;
    }
    const auto &call = e.Cast<duckdb::BoundFunctionExpression>();
    if (call.Function().GetName() != "list_value") {
        return std::nullopt;
    }
    return std::cref(call.GetChildren());
}

/// Return whether a constant list holds `n` values, none NULL.
/// @param value The list.
/// @param n How many.
/// @return Whether it does.
bool holds_values(const duckdb::Value &value, std::size_t n) {
    if (value.IsNull() || value.type().id() != duckdb::LogicalTypeId::LIST) {
        return false;
    }
    const auto &items = duckdb::ListValue::GetChildren(value);
    return items.size() == n &&
           std::ranges::none_of(items, [](const duckdb::Value &v) { return v.IsNull(); });
}

/// Return whether a row of a matrix argument is known at bind to be `n`
/// values long with no NULL among them: a constant's, a list literal's
/// whose values are not NULL constants, an ARRAY's.
/// @param row The row's expression.
/// @param n The matrix's rows.
/// @return Whether it is.
bool known_row(const duckdb::Expression &row, std::size_t n) {
    const auto &e = uncast(row).get();
    const auto &type = e.GetReturnType();
    if (e.GetExpressionClass() == duckdb::ExpressionClass::BOUND_CONSTANT) {
        return holds_values(e.Cast<duckdb::BoundConstantExpression>().GetValue(), n);
    }
    if (type.id() == duckdb::LogicalTypeId::ARRAY) {
        return duckdb::ArrayType::GetSize(type) == n;
    }
    const auto items = literal_items(e);
    return items && items->get().size() == n &&
           std::ranges::none_of(items->get(),
                                [](const auto &item) { return is_null_constant(*item); });
}

/// Return the order of a matrix argument when bind knows it square without
/// evaluating it: a constant whose rows are all p values and none NULL, a
/// list literal whose rows are (known_row), an ARRAY of ARRAYs of one size.
/// Anything the rows would refuse for its shape (ragged, a NULL) is not
/// known, so the memory check at bind never refuses what the rows would
/// refuse otherwise: the shape first, as at execution.
/// @param expression The argument.
/// @return Its order, or none when not known square.
std::optional<std::size_t> known_order(const duckdb::Expression &expression) {
    const auto &e = uncast(expression).get();
    const auto &type = e.GetReturnType();
    if (e.GetExpressionClass() == duckdb::ExpressionClass::BOUND_CONSTANT) {
        const auto &value = e.Cast<duckdb::BoundConstantExpression>().GetValue();
        if (value.IsNull() || type.id() != duckdb::LogicalTypeId::LIST) {
            return std::nullopt;
        }
        const auto &rows = duckdb::ListValue::GetChildren(value);
        const auto n = rows.size();
        if (!std::ranges::all_of(rows,
                                 [n](const duckdb::Value &r) { return holds_values(r, n); })) {
            return std::nullopt;
        }
        return n;
    }
    if (type.id() == duckdb::LogicalTypeId::ARRAY) {
        const auto n = duckdb::ArrayType::GetSize(type);
        const auto &row = duckdb::ArrayType::GetChildType(type);
        if (row.id() == duckdb::LogicalTypeId::ARRAY && duckdb::ArrayType::GetSize(row) == n) {
            return n;
        }
        return std::nullopt;
    }
    const auto items = literal_items(e);
    if (!items) {
        return std::nullopt;
    }
    const auto n = items->get().size();
    if (!std::ranges::all_of(items->get(), [n](const auto &row) { return known_row(*row, n); })) {
        return std::nullopt;
    }
    return n;
}

/// Return how many right-hand sides a DOUBLE[][] b holds when bind knows
/// each to be `p` values with no NULL, at least one (known_rhs).
/// @param b b's expression.
/// @param p The matrix's order.
/// @return Its right-hand sides, or none when not known.
std::optional<std::size_t> known_rhs_rows(const duckdb::Expression &b, std::size_t p) {
    const auto &e = uncast(b).get();
    const auto &type = e.GetReturnType();
    if (e.GetExpressionClass() == duckdb::ExpressionClass::BOUND_CONSTANT) {
        const auto &value = e.Cast<duckdb::BoundConstantExpression>().GetValue();
        if (value.IsNull() || type.id() != duckdb::LogicalTypeId::LIST) {
            return std::nullopt;
        }
        const auto &rhs = duckdb::ListValue::GetChildren(value);
        if (rhs.empty() ||
            !std::ranges::all_of(rhs, [p](const duckdb::Value &r) { return holds_values(r, p); })) {
            return std::nullopt;
        }
        return rhs.size();
    }
    if (type.id() == duckdb::LogicalTypeId::ARRAY) {
        const auto n = duckdb::ArrayType::GetSize(type);
        const auto &row = duckdb::ArrayType::GetChildType(type);
        if (n > 0 && row.id() == duckdb::LogicalTypeId::ARRAY &&
            duckdb::ArrayType::GetSize(row) == p) {
            return n;
        }
        return std::nullopt;
    }
    const auto items = literal_items(e);
    if (!items || items->get().empty() ||
        !std::ranges::all_of(items->get(), [p](const auto &row) { return known_row(*row, p); })) {
        return std::nullopt;
    }
    return items->get().size();
}

/// Return how many right-hand sides b holds when bind knows each to be `p`
/// values with no NULL (known_row): one for a DOUBLE[] b; for a DOUBLE[][]
/// b, a constant's, a list literal's or an ARRAY's rows, at least one. A b
/// its rows would refuse for its shape is not known, so the memory check at
/// bind never refuses what the rows would refuse otherwise.
/// @param b b's expression.
/// @param rows Whether b is a list of right-hand sides.
/// @param p The matrix's order.
/// @return Its right-hand sides, or none when not known.
std::optional<std::size_t> known_rhs(const duckdb::Expression &b, bool rows, std::size_t p) {
    if (rows) {
        return known_rhs_rows(b, p);
    }
    return known_row(b, p) ? std::optional<std::size_t>(1) : std::nullopt;
}

/// Refuse at bind, before a row is read, a call whose matrix's width is
/// known and whose block (need_of) cannot fit in memory_limit; a statement
/// that only binds (PREPARE, CREATE VIEW, EXPLAIN) alike. It changes nothing
/// itself (ADR 0046): the user chooses the limit or the columns. A width
/// refused for its shape (0, past max_columns) is left to the rows, which
/// refuse it with its own message.
/// @param kind The function.
/// @param p The matrix's order, if known.
/// @param rhs The right-hand sides: 1, the least, when not known.
/// @param context The client's context: its memory_limit.
/// @throws duckdb::BinderException when the block cannot fit.
void require_memory(const Kind &kind, std::optional<std::size_t> p, std::size_t rhs,
                    duckdb::ClientContext &context) {
    if (!p || *p == 0 || *p > linalg::max_columns) {
        return;
    }
    const auto need = bytes_of(need_of(kind, *p, rhs));
    const auto limit = memory_limit(context);
    if (need > limit) {
        throw duckdb::BinderException(too_large(kind, *p, need, limit));
    }
}

/// The bind of eigh, cholesky and inv: the thread bound (require_threads),
/// then the memory check when the width is known.
/// @tparam K The function.
/// @param input The call's arguments, cast to DOUBLE[][].
/// @return No bind data.
/// @throws duckdb::BinderException when threads passes the bound, or the
///         call cannot fit in memory_limit.
template <const Kind *K>
duckdb::unique_ptr<duckdb::FunctionData> bind_matrix(duckdb::BindScalarFunctionInput &input) {
    extension::require_threads(K->name, "LAPACK", input.GetClientContext());
    require_memory(*K, known_order(*input.GetArguments().at(0)), 1, input.GetClientContext());
    return nullptr;
}

/// sqlearn_solve's bind: the thread bound (require_threads), then the memory
/// check when the matrix's order and b's right-hand sides are both known,
/// each of its shape (known_order, known_rhs); none otherwise, a NULL b
/// among them, whose answer is NULL and takes no memory.
/// @param input The call's arguments, cast.
/// @return No bind data.
/// @throws duckdb::BinderException when threads passes the bound, or the
///         call cannot fit in memory_limit.
duckdb::unique_ptr<duckdb::FunctionData> bind_solve(duckdb::BindScalarFunctionInput &input) {
    extension::require_threads(solve_kind.name, "LAPACK", input.GetClientContext());
    const auto p = known_order(*input.GetArguments().at(0));
    if (!p) {
        return nullptr;
    }
    const auto &b = *input.GetArguments().at(1);
    const auto rhs = known_rhs(b, b_is_bound_rows(b.GetReturnType()), *p);
    if (!rhs) {
        return nullptr;
    }
    require_memory(solve_kind, p, *rhs, input.GetClientContext());
    return nullptr;
}

/// Build one of the four: ANY arguments, so that what is not a matrix is
/// refused at bind with Why: and Fix:, not cast; NULLs handled by the
/// function itself (a NULL matrix or b gives NULL).
/// @param name The function's name.
/// @param arity Its arguments.
/// @param result Its result's type (solve's is set again by its types'
///        callback).
/// @param function Its body.
/// @param resolve Its types' callback.
/// @param bind Its bind: the memory check.
/// @return The function, to register.
duckdb::ScalarFunction make_function(std::string_view name, std::size_t arity,
                                     duckdb::LogicalType result, duckdb::scalar_function_t function,
                                     duckdb::resolve_scalar_types_t resolve,
                                     duckdb::bind_scalar_function_t bind) {
    duckdb::ScalarFunction made(
        duckdb::Identifier(name),
        duckdb::vector<duckdb::LogicalType>(arity, duckdb::LogicalType::ANY), std::move(result),
        std::move(function));
    made.SetResolveTypesCallback(resolve);
    made.SetBindCallback(bind);
    made.SetNullHandling(duckdb::FunctionNullHandling::SPECIAL_HANDLING);
    made.SetFallible();
    return made;
}

/// eigh's result: STRUCT(values DOUBLE[], vectors DOUBLE[][]).
/// @return The type.
duckdb::LogicalType eigh_type() {
    duckdb::child_list_t<duckdb::LogicalType> parts;
    parts.emplace_back("values", doubles_type());
    parts.emplace_back("vectors", rows_type());
    return duckdb::LogicalType::STRUCT(std::move(parts));
}

/// inv's result: STRUCT(inv DOUBLE[][], rcond DOUBLE).
/// @return The type.
duckdb::LogicalType inv_type() {
    duckdb::child_list_t<duckdb::LogicalType> parts;
    parts.emplace_back("inv", rows_type());
    parts.emplace_back("rcond", duckdb::LogicalType::DOUBLE);
    return duckdb::LogicalType::STRUCT(std::move(parts));
}

} // namespace

void register_linalg(duckdb::ExtensionLoader &loader) {
    loader.RegisterFunction(make_function(eigh_name, 1, eigh_type(), eigh_function,
                                          resolve_matrix<&eigh_name>, bind_matrix<&eigh_kind>));
    loader.RegisterFunction(make_function(cholesky_name, 1, rows_type(), cholesky_function,
                                          resolve_matrix<&cholesky_name>,
                                          bind_matrix<&cholesky_kind>));
    loader.RegisterFunction(
        make_function(solve_name, 2, solve_type(false), solve_function, resolve_solve, bind_solve));
    loader.RegisterFunction(make_function(inv_name, 1, inv_type(), inv_function,
                                          resolve_matrix<&inv_name>, bind_matrix<&inv_kind>));
}

} // namespace sq::extension
