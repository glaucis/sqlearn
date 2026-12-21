/// @file
/// A model's answers read: a buffer of numbers copied column by column into
/// rows of DuckDB's own; any other array given to duckdb-python's numpy reader;
/// without numpy, Python values converted one by one. Every way ends in a name
/// DuckDB's queries read.
#include "bindings/answers.hpp"

#include "bindings/guard.hpp"
#include "core/error.hpp"
#include "feed/predictions.hpp"
#include "raw/borrowed.hpp"

#include "duckdb/common/allocator.hpp"
#include "duckdb/common/enum_util.hpp" // IWYU pragma: keep
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/optionally_owned_ptr.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/type_util.hpp" // IWYU pragma: keep
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/vector.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/common/vector/flat_vector.hpp"
#include "duckdb/common/vector_size.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/parser/tableref/column_data_ref.hpp"
#include "duckdb/planner/bound_statement.hpp" // IWYU pragma: keep
#include "duckdb_python/pyconnection/pyconnection.hpp"
#include "duckdb_python/pyconnection/seam.hpp"
#include "query/query.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>
#include <pybuffer.h> // IWYU pragma: keep
// nanobind's caster for a source's handle, which the calls below use through
// templates, so no symbol of it is named here.
#include <nanobind/stl/shared_ptr.h> // IWYU pragma: keep

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <format>
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <tuple>
#include <type_traits>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

using Rows = duckdb::ColumnDataCollection;
using Shape = std::vector<std::size_t>;

/// Return `WrongShapeError`, one class for the process, so every load of the
/// module gives the same. Never dropped: it outlives the interpreter, as a type
/// does.
nb::handle wrong_shape_error() {
    static const nb::handle error = [] {
        const nb::object base = nb::module_::import_("sqlearn.errors").attr("SqlearnError");
        const nb::object made = nb::steal(PyErr_NewExceptionWithDoc(
            "sqlearn._native.WrongShapeError",
            "A model returned something else than one answer for each row.", base.ptr(), nullptr));
        if (!made.is_valid()) {
            throw nb::python_error();
        }
        return nb::object(made).release();
    }();
    return error;
}

/// Raise `WrongShapeError` in the three-part form.
[[noreturn]] void refuse_shape(const Method &method, std::string what) {
    const core::UserError error(
        std::move(what),
        method.probabilities
            ? "sqlearn keeps one column of probabilities for each class, beside the row each is of."
            : "sqlearn keeps one column, prediction, beside the row each value is of.",
        method.probabilities
            ? std::format("use a model whose {} returns one row of class probabilities per row.",
                          method.name)
            : std::format("use a model whose {} returns one value per row.", method.name));
    const std::string message = error.message();
    PyErr_SetObject(wrong_shape_error().ptr(), nb::str(message.data(), message.size()).ptr());
    throw nb::python_error();
}

/// Refuse a shape that is not one value, or one row of probabilities, for each
/// row.
/// @param method The method.
/// @param shape The shape of what it returned, as numpy's.
/// @param rows The rows it was given.
void check_shape(const Method &method, const Shape &shape, std::size_t rows) {
    const bool fits = method.probabilities
                          ? shape.size() == 2 && shape.front() == rows && shape.back() > 0
                          : shape.size() == 1 && shape.front() == rows;
    if (fits) {
        return;
    }
    std::string shown;
    for (const std::size_t size : shape) {
        shown += shown.empty() ? "" : ", ";
        shown += std::to_string(size);
    }
    // As Python writes a tuple.
    shown += shape.size() == 1 ? "," : "";
    refuse_shape(method,
                 std::format("the model's {} returned an array of shape ({}), not {} for each of "
                             "the {} rows.",
                             method.name, shown,
                             method.probabilities ? "one row of class probabilities" : "one value",
                             rows));
}

/// Name the columns of answers.
/// @param method The method.
/// @param classes How many columns there are.
std::vector<std::string> outputs_of(const Method &method, std::size_t classes) {
    if (!method.probabilities) {
        return {std::string(feed::prediction)};
    }
    std::vector<std::string> names;
    names.reserve(classes);
    for (std::size_t at = 0; at < classes; ++at) {
        names.push_back(std::format("{}{}", feed::proba_prefix, at));
    }
    return names;
}

/// A Python object's memory, as its buffer lends it.
class Lent {
public:
    /// Ask an object for it.
    /// @param object The object.
    explicit Lent(nb::handle object) {
        if (PyObject_CheckBuffer(object.ptr()) == 0) {
            return;
        }
        lent_ = PyObject_GetBuffer(object.ptr(), &view_, PyBUF_FULL_RO) == 0;
        if (!lent_) {
            // numpy lends no dates, for one; the user's interrupt passes.
            if (PyErr_ExceptionMatches(PyExc_Exception) == 0) {
                throw nb::python_error();
            }
            PyErr_Clear();
        }
    }
    Lent(const Lent &) = delete;
    Lent(Lent &&) = delete;
    Lent &operator=(const Lent &) = delete;
    Lent &operator=(Lent &&) = delete;
    ~Lent() {
        if (lent_) {
            PyBuffer_Release(&view_);
        }
    }

    /// Return the type its numbers are kept as.
    /// @return It; nothing when it lends none, or no numbers DuckDB has: one of
    ///         another byte order, a half or a long double, a complex one.
    [[nodiscard]] std::optional<duckdb::LogicalType> type() const {
        using duckdb::LogicalType;
        if (!lent_) {
            return std::nullopt;
        }
        // Without a format the buffer is one of bytes. `@` is the machine's own
        // sizes and order, and the default; `=` its order.
        std::string_view format = view_.format == nullptr ? "B" : view_.format;
        if (format.starts_with('@') || format.starts_with('=')) {
            format.remove_prefix(1);
        }
        if (format.size() != 1) {
            return std::nullopt;
        }
        // The letter says the kind, the item its size: a C long's differs.
        const auto sized = [&](const std::optional<LogicalType> &one,
                               const std::optional<LogicalType> &two, const LogicalType &four,
                               const LogicalType &eight) -> std::optional<LogicalType> {
            switch (view_.itemsize) {
            case sizeof(std::int8_t):
                return one;
            case sizeof(std::int16_t):
                return two;
            case sizeof(std::int32_t):
                return four;
            case sizeof(std::int64_t):
                return eight;
            default:
                return std::nullopt;
            }
        };
        const char letter = format.front();
        if (letter == '?') {
            return LogicalType::BOOLEAN;
        }
        if (std::string_view("bhilqn").contains(letter)) {
            return sized(LogicalType::TINYINT, LogicalType::SMALLINT, LogicalType::INTEGER,
                         LogicalType::BIGINT);
        }
        if (std::string_view("BHILQN").contains(letter)) {
            return sized(LogicalType::UTINYINT, LogicalType::USMALLINT, LogicalType::UINTEGER,
                         LogicalType::UBIGINT);
        }
        if (std::string_view("fdg").contains(letter)) {
            return sized(std::nullopt, std::nullopt, LogicalType::FLOAT, LogicalType::DOUBLE);
        }
        return std::nullopt;
    }

    /// Return its shape, as numpy's.
    [[nodiscard]] Shape shape() const {
        Shape shape;
        for (const Py_ssize_t size :
             raw::borrow(view_.shape, static_cast<std::size_t>(view_.ndim))) {
            shape.push_back(static_cast<std::size_t>(size));
        }
        return shape;
    }

    /// Copy its numbers, a column after another, whatever its strides.
    [[nodiscard]] std::vector<std::byte> by_column() const {
        std::vector<std::byte> bytes(static_cast<std::size_t>(view_.len));
        if (!bytes.empty() && PyBuffer_ToContiguous(bytes.data(), &view_, view_.len, 'F') != 0) {
            throw nb::python_error();
        }
        return bytes;
    }

private:
    Py_buffer view_{};
    bool lent_ = false;
};

/// Fill a column of a chunk with numbers, a NaN as missing.
/// @param numbers Their bytes.
/// @param column The column, of type `Number`.
template <typename Number> void fill(std::span<const std::byte> numbers, duckdb::Vector &column) {
    const std::size_t count = numbers.size() / sizeof(Number);
    const auto values = raw::borrow(duckdb::FlatVector::GetDataMutable<Number>(column), count);
    std::ranges::copy(numbers, std::as_writable_bytes(values).begin());
    if constexpr (std::is_floating_point_v<Number>) {
        std::size_t at = 0;
        for (const Number value : values) {
            if (std::isnan(value)) {
                duckdb::FlatVector::SetNull(column, at, true);
            }
            ++at;
        }
    }
}

/// Fill a column of a chunk with numbers of the column's own type.
/// @param numbers Their bytes.
/// @param column The column.
void fill_typed(std::span<const std::byte> numbers, duckdb::Vector &column) {
    using duckdb::PhysicalType;
    const PhysicalType type = column.GetType().InternalType();
    if (type == PhysicalType::FLOAT) {
        fill<float>(numbers, column);
    } else if (type == PhysicalType::DOUBLE) {
        fill<double>(numbers, column);
    } else if (type == PhysicalType::BOOL) {
        // Any byte but 0 is true, and DuckDB's own is 1.
        std::ranges::transform(
            numbers,
            raw::borrow(duckdb::FlatVector::GetDataMutable<bool>(column), numbers.size()).begin(),
            [](std::byte value) { return value != std::byte{0}; });
    } else if (type == PhysicalType::INT8) {
        fill<std::int8_t>(numbers, column);
    } else if (type == PhysicalType::UINT8) {
        fill<std::uint8_t>(numbers, column);
    } else if (type == PhysicalType::INT16) {
        fill<std::int16_t>(numbers, column);
    } else if (type == PhysicalType::UINT16) {
        fill<std::uint16_t>(numbers, column);
    } else if (type == PhysicalType::INT32) {
        fill<std::int32_t>(numbers, column);
    } else if (type == PhysicalType::UINT32) {
        fill<std::uint32_t>(numbers, column);
    } else if (type == PhysicalType::INT64) {
        fill<std::int64_t>(numbers, column);
    } else {
        fill<std::uint64_t>(numbers, column);
    }
}

/// Register rows DuckDB holds.
/// @param rows The rows.
/// @param outputs Their columns' names.
/// @param registrar The connection.
/// @return The answers they are.
Answers held(duckdb::shared_ptr<Rows> rows, std::vector<std::string> outputs,
             duckdb::DuckDBPyConnection &registrar) {
    duckdb::vector<duckdb::Identifier> names;
    for (const std::string &output : outputs) {
        names.emplace_back(output);
    }
    auto source = duckdb::DuckDBPySeam::RegisterTableRef(
        *registrar.con.GetConnection().context,
        duckdb::make_uniq<duckdb::ColumnDataRef>(
            duckdb::optionally_owned_ptr<Rows>(std::move(rows)), names),
        std::string());
    std::string from = duckdb::SQLQuotedIdentifier::ToString(source->Name());
    return {.source = std::move(source), .from = std::move(from), .outputs = std::move(outputs)};
}

/// Read an array of numbers, or of booleans, through its buffer.
/// @param array The object.
/// @param rows The rows the method was given.
/// @param method The method.
/// @param registrar The connection.
/// @return The answers; nothing when it lends no such buffer.
std::optional<Answers> numbers_of(nb::handle array, std::size_t rows, const Method &method,
                                  duckdb::DuckDBPyConnection &registrar) {
    // Python's bytes are one value of text or none, as numpy has it.
    if (PyBytes_Check(array.ptr()) != 0) {
        return std::nullopt;
    }
    const Lent lent(array);
    const auto type = lent.type();
    if (!type) {
        return std::nullopt;
    }
    const Shape shape = lent.shape();
    check_shape(method, shape, rows);
    const std::vector<std::byte> bytes = lent.by_column();
    auto outputs = outputs_of(method, shape.back());
    const duckdb::vector<duckdb::LogicalType> types(outputs.size(), *type);
    const std::size_t size = duckdb::GetTypeIdSize(type->InternalType());
    auto &allocator = duckdb::Allocator::DefaultAllocator();
    auto kept = duckdb::make_shared_ptr<Rows>(allocator, types);
    for (std::size_t first = 0; first < rows; first += STANDARD_VECTOR_SIZE) {
        const std::size_t count = std::min<std::size_t>(rows - first, STANDARD_VECTOR_SIZE);
        duckdb::DataChunk chunk;
        chunk.Initialize(allocator, types);
        chunk.SetChildCardinality(count);
        for (std::size_t at = 0; at < types.size(); ++at) {
            fill_typed(std::span(bytes).subspan(((at * rows) + first) * size, count * size),
                       chunk.data.at(at));
        }
        kept->Append(chunk);
    }
    return held(std::move(kept), std::move(outputs), registrar);
}

/// Return numpy when it is installed.
/// @return The module, or null.
nb::object numpy_or_null() {
    try {
        return nb::module_::import_("numpy");
    } catch (const nb::python_error &error) {
        if (!error.matches(PyExc_ModuleNotFoundError)) {
            throw;
        }
        return {};
    }
}

/// Return an array's shape.
Shape shape_of(const nb::object &array) {
    const nb::object sizes = array.attr("shape");
    Shape shape;
    shape.reserve(nb::len(sizes));
    for (const nb::handle size : sizes) {
        shape.push_back(nb::cast<std::size_t>(size));
    }
    return shape;
}

/// Register a Python object DuckDB's Python reads.
/// @param object The object.
/// @param method The method, for a refusal.
/// @param registrar The connection.
/// @return The registration.
/// @throws core::UserError When DuckDB cannot read it.
std::shared_ptr<duckdb::SourceHandle> registered(const nb::object &object, const Method &method,
                                                 duckdb::DuckDBPyConnection &registrar) {
    try {
        return duckdb::DuckDBPySeam::RegisterSource(registrar, object, std::string());
    } catch (const duckdb::Exception &error) {
        throw core::UserError(std::format("DuckDB could not read what {} returned.", method.shown),
                              query::first_line(duckdb::ErrorData(error)),
                              "make the model return one kind of value, one DuckDB can hold.");
    }
}

/// Return an array of times in a unit DuckDB's reader has: seconds, or finer to
/// a nanosecond.
/// @param numpy The module.
/// @param array The array, of numpy's `datetime64` or `timedelta64`.
/// @param kind Its kind, "M" or "m".
/// @return The array, and whether its values are days, kept as DATE.
std::pair<nb::object, bool> in_duckdbs_unit(const nb::object &numpy, const nb::object &array,
                                            const std::string &kind) {
    const nb::object data = numpy.attr("datetime_data")(array.attr("dtype"));
    const auto unit = nb::cast<std::string>(data.attr("__getitem__")(0));
    const auto count = nb::cast<int>(data.attr("__getitem__")(1));
    const auto as = [&](std::string_view wanted) {
        return array.attr("astype")(nb::str(std::format("{}8[{}]", kind, wanted).c_str()));
    };
    const bool finer = unit == "s" || unit == "ms" || unit == "us" || unit == "ns";
    if (finer) {
        return {count == 1 ? array : nb::object(as(unit)), false};
    }
    if (unit == "ps" || unit == "fs" || unit == "as") {
        return {array, false}; // finer than DuckDB has: its reader refuses it
    }
    const bool days = kind == "M" && unit != "h" && unit != "m";
    return {as("s"), days};
}

/// Read what a method returned through numpy.
/// @param numpy The module.
/// @param returned What it returned.
/// @param rows The rows the method was given.
/// @param method The method.
/// @param registrar The connection.
/// @return The answers.
Answers through_numpy(const nb::object &numpy, const nb::object &returned, std::size_t rows,
                      const Method &method, duckdb::DuckDBPyConnection &registrar) {
    nb::object array = numpy.attr("asarray")(returned);
    const Shape shape = shape_of(array);
    check_shape(method, shape, rows);
    const auto kind = nb::cast<std::string>(nb::str(nb::object(array.attr("dtype").attr("kind"))));
    bool days = false;
    if (kind == "M" || kind == "m") {
        std::tie(array, days) = in_duckdbs_unit(numpy, array, kind);
    }
    if (kind == "U" || kind == "T") {
        // As Python's own text, which DuckDB reads as VARCHAR, never as an ENUM
        // of the batch's. Of a list, from the list: numpy wrote its NaN as text.
        const bool listed =
            nb::isinstance<nb::list>(returned) || nb::isinstance<nb::tuple>(returned);
        array = listed ? numpy.attr("asarray")(returned, nb::arg("dtype") = "O")
                       : array.attr("astype")("O");
    } else if (!nb::cast<bool>(array.attr("dtype").attr("isnative"))) {
        array = array.attr("astype")(array.attr("dtype").attr("newbyteorder")("="));
    }
    if (auto numbers = numbers_of(array, rows, method, registrar)) {
        return *std::move(numbers);
    }
    auto outputs = outputs_of(method, shape.back());
    const nb::object columns = array.attr("T");
    nb::dict by_name;
    for (std::size_t at = 0; at < outputs.size(); ++at) {
        const std::string &output = outputs.at(at);
        by_name[nb::str(output.data(), output.size())] =
            method.probabilities ? nb::object(columns.attr("__getitem__")(at)) : array;
    }
    auto source = registered(by_name, method, registrar);
    std::string from = duckdb::SQLQuotedIdentifier::ToString(source->Name());
    if (days) {
        from = std::format("(SELECT CAST(COLUMNS(*) AS DATE) FROM {})", from);
    }
    return {.source = std::move(source), .from = std::move(from), .outputs = std::move(outputs)};
}

/// Return an object as Python's list: itself, a tuple's, or what its own
/// `to_list` or `tolist` gives.
/// @param object The object.
/// @return The list; null for any other object.
nb::object as_list(const nb::object &object) {
    if (nb::isinstance<nb::list>(object)) {
        return object;
    }
    if (nb::isinstance<nb::tuple>(object)) {
        return nb::list(object);
    }
    for (const char *const method : {"to_list", "tolist"}) {
        if (const nb::object call = attribute_or_none(object, method); !call.is_none()) {
            nb::object list = call();
            return nb::isinstance<nb::list>(list) ? list : nb::object();
        }
    }
    return {};
}

/// Return a Python value as DuckDB is to read it: a NaN is a missing one.
nb::object given_or_none(nb::handle value) {
    const bool missing =
        PyFloat_Check(value.ptr()) != 0 && std::isnan(PyFloat_AsDouble(value.ptr()));
    return missing ? nb::none() : nb::borrow(value);
}

/// Python values, a tuple of them a row.
struct Table {
    nb::list rows;
    Shape shape; ///< the one numpy would give them
};

/// Return a list's values a row each: a list or a tuple in it is a row of
/// several.
/// @param listed The list.
/// @return Them. A list of lists of one length has two sizes, any other one.
Table table_of(const nb::object &listed) {
    Table table;
    std::size_t width = 0;
    bool square = nb::len(listed) > 0;
    for (const nb::handle value : nb::borrow<nb::list>(listed)) {
        nb::list row;
        if (nb::isinstance<nb::list>(value) || nb::isinstance<nb::tuple>(value)) {
            for (const nb::handle one : nb::borrow(value)) {
                row.append(given_or_none(one));
            }
            width = table.rows.size() == 0 ? row.size() : width;
            square = square && row.size() == width;
        } else {
            row.append(given_or_none(value));
            square = false;
        }
        table.rows.append(nb::tuple(row));
    }
    table.shape.push_back(table.rows.size());
    if (square) {
        table.shape.push_back(width);
    }
    return table;
}

/// Read what a method returned as Python values, without numpy.
/// @param returned What it returned.
/// @param rows The rows the method was given.
/// @param method The method.
/// @param registrar The connection.
/// @return The answers.
/// @throws core::UserError When it gives no list.
Answers as_values(const nb::object &returned, std::size_t rows, const Method &method,
                  duckdb::DuckDBPyConnection &registrar) {
    const nb::object listed = as_list(returned);
    if (!listed.is_valid()) {
        const std::string kind = type_kind(returned);
        throw core::UserError(
            std::format("sqlearn cannot read the {} {} returned without numpy.", kind,
                        method.shown),
            "it is no array of numbers, nor a list, nor has it to_list() or tolist().",
            "install numpy (uv add numpy), or make the model return a list.");
    }
    const auto [table, shape] = table_of(listed);
    check_shape(method, shape, rows);
    auto outputs = outputs_of(method, shape.back());
    if (rows == 0) {
        return {.source = nullptr,
                .from = std::format("(SELECT CAST(NULL AS DOUBLE) AS {} LIMIT 0)",
                                    duckdb::SQLIdentifier::ToString(outputs.front())),
                .outputs = std::move(outputs)};
    }
    std::shared_ptr<duckdb::SourceHandle> source;
    try {
        source = nb::cast<std::shared_ptr<duckdb::SourceHandle>>(
            nb::cast(registrar.shared_from_this()).attr("_register_values")(table));
    } catch (const nb::python_error &error) {
        if (!error.matches(nb::module_::import_("duckdb").attr("Error"))) {
            throw;
        }
        const std::string reason = printable(nb::str(error.value()));
        throw core::UserError(std::format("DuckDB could not read what {} returned.", method.shown),
                              reason.substr(0, reason.find('\n')),
                              "make the model return one kind of value, one DuckDB can hold.");
    }
    std::string items;
    for (std::size_t at = 0; at < outputs.size(); ++at) {
        items += std::format("{}col{} AS {}", at == 0 ? "" : ", ", at,
                             duckdb::SQLIdentifier::ToString(outputs.at(at)));
    }
    std::string from = std::format("(SELECT {} FROM {})", items,
                                   duckdb::SQLQuotedIdentifier::ToString(source->Name()));
    return {.source = std::move(source), .from = std::move(from), .outputs = std::move(outputs)};
}

} // namespace

Answers answers_of(const nb::object &returned, std::size_t rows, const Method &method,
                   duckdb::DuckDBPyConnection &registrar) {
    if (auto numbers = numbers_of(returned, rows, method, registrar)) {
        return *std::move(numbers);
    }
    const nb::object numpy = numpy_or_null();
    return numpy.is_valid() ? through_numpy(numpy, returned, rows, method, registrar)
                            : as_values(returned, rows, method, registrar);
}

void check_classes(const Method &method, std::size_t earlier, std::size_t later) {
    if (earlier != later) {
        refuse_shape(method, std::format("the model's {} returned {} columns for earlier rows and "
                                         "{} for later ones.",
                                         method.name, earlier, later));
    }
}

void add_answers(nb::module_ &m) {
    m.attr("WrongShapeError") = wrong_shape_error();
}

} // namespace sq::bindings
