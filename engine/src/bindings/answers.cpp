/// @file
/// A model's answers read: a buffer of numbers copied column by column into
/// rows of DuckDB's own; any other array given to duckdb-python's numpy reader;
/// without numpy, Python values converted one by one. Every way ends in a name
/// DuckDB's queries read.
#include "bindings/answers.hpp"

#include "bindings/guard.hpp"
#include "bindings/held.hpp"
#include "core/error.hpp"
#include "feed/predictions.hpp"
#include "raw/borrowed.hpp"

#include "duckdb/common/allocator.hpp"
#include "duckdb/common/enum_util.hpp" // IWYU pragma: keep
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp" // IWYU pragma: keep
#include "duckdb/common/identifier.hpp"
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
#include <unordered_map>
#include <unordered_set>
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

/// Say whether an item of a list is a row of several values: a list, a tuple or
/// an array.
/// @param item The item.
/// @param array numpy's array class, or None when it is not loaded.
bool is_row(nb::handle item, const nb::object &array) {
    if (nb::isinstance<nb::list>(item) || nb::isinstance<nb::tuple>(item)) {
        return true;
    }
    return !array.is_none() && PyObject_IsInstance(item.ptr(), array.ptr()) == 1 &&
           nb::cast<std::size_t>(item.attr("ndim")) > 0;
}

/// Refuse a list that is neither all values nor all rows of one length, which
/// numpy refuses in words of its own and Python's values alone would hide.
/// @param method The method.
/// @param listed The list or the tuple.
/// @param rows The rows the method was given.
void check_items(const Method &method, const nb::object &listed, std::size_t rows) {
    const nb::object array = loaded_attribute("numpy", "ndarray");
    std::optional<std::size_t> width;
    std::size_t several = 0;
    bool even = true;
    for (const nb::handle item : listed) {
        if (!is_row(item, array)) {
            continue;
        }
        ++several;
        even = even && nb::len(item) == width.value_or(nb::len(item));
        width = nb::len(item);
        const bool plain = nb::isinstance<nb::list>(item) || nb::isinstance<nb::tuple>(item);
        for (const nb::handle value : plain ? nb::borrow(item) : nb::object(nb::list())) {
            even = even && !is_row(value, array);
        }
    }
    if (several > 0 && (!even || several != nb::len(listed))) {
        refuse_shape(method, std::format("the model's {} returned a list that is neither one "
                                         "value nor one row of values for each of the {} rows.",
                                         method.name, rows));
    }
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
    auto source =
        held_source(*registrar.con.GetConnection().context, std::move(rows), std::move(names));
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
                              std::string(feed::answers_fix));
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

/// Say whether an object is an instance of a class, or of one of a tuple's.
bool is_one_of(nb::handle object, const nb::object &classes) {
    const int found = PyObject_IsInstance(object.ptr(), classes.ptr());
    if (found < 0) {
        throw nb::python_error();
    }
    return found == 1;
}

/// The classes the reading of objects tells apart. numpy is loaded.
struct Classes {
    /// Those whose objects DuckDB's reader has a type for: any other object it
    /// keeps as its text.
    nb::tuple typed;
    nb::object scalar = loaded_attribute("numpy", "generic");
    nb::object duration = loaded_attribute("numpy", "timedelta64");
    nb::object fraction = loaded_attribute("numpy", "floating");
    nb::object array = loaded_attribute("numpy", "ndarray");
};

/// Return the classes, as the modules loaded have them.
Classes classes_now() {
    struct Named {
        const char *module;
        std::vector<const char *> names;
    };
    const std::vector<Named> known{
        {.module = "builtins",
         .names = {"str", "int", "float", "bytes", "bytearray", "memoryview", "list", "tuple",
                   "dict"}},
        {.module = "decimal", .names = {"Decimal"}},
        {.module = "uuid", .names = {"UUID"}},
        {.module = "datetime", .names = {"datetime", "date", "time", "timedelta"}},
        {.module = "numpy", .names = {"ndarray", "datetime64"}},
        {.module = "duckdb", .names = {"Value"}},
    };
    nb::list typed;
    typed.append(nb::none().type());
    for (const Named &one : known) {
        for (const char *const name : one.names) {
            if (const nb::object found = loaded_attribute(one.module, name); !found.is_none()) {
                typed.append(found);
            }
        }
    }
    if (const nb::object missing = loaded_attribute("pandas", "NA"); !missing.is_none()) {
        typed.append(missing.type());
    }
    return {.typed = nb::tuple(typed)};
}

/// Return the Python value a scalar of numpy's holds, a NaN always as Python's.
/// @param value An object DuckDB's reader has no type for.
/// @param classes The classes.
/// @return It; null for any other object, and for a scalar whose `item()` is
///         another value than it: a duration in nanoseconds or in months gives
///         a bare count, a long double itself, a record a tuple without names.
nb::object held_by_scalar(nb::handle value, const Classes &classes) {
    if (!is_one_of(value, classes.scalar)) {
        return {};
    }
    nb::object held = value.attr("item")();
    if (is_one_of(value, classes.duration)) {
        return PyLong_Check(held.ptr()) != 0 ? nb::object() : held;
    }
    // A bool is an int.
    if (PyLong_Check(held.ptr()) != 0 || PyFloat_Check(held.ptr()) != 0) {
        return held;
    }
    if (is_one_of(value, classes.fraction)) {
        nb::object nearest = nb::float_(nb::borrow(value));
        return std::isnan(PyFloat_AsDouble(nearest.ptr())) ? nearest : nb::object();
    }
    return {};
}

/// Say whether a value is an array of objects, which DuckDB's reader reads as a
/// list.
bool is_array_of_objects(nb::handle value, const Classes &classes) {
    return is_one_of(value, classes.array) && nb::cast<std::size_t>(value.attr("ndim")) > 0 &&
           nb::cast<bool>(value.attr("dtype").attr("hasobject"));
}

/// Say whether a value holds others: a list, a tuple, a dict or an array of
/// objects.
bool holds_values(nb::handle value, const Classes &classes) {
    return nb::isinstance<nb::list>(value) || nb::isinstance<nb::tuple>(value) ||
           nb::isinstance<nb::dict>(value) || is_array_of_objects(value, classes);
}

/// Return the values one that holds others holds, a dict's without its keys.
nb::list values_in(nb::handle value) {
    if (nb::isinstance<nb::dict>(value)) {
        return nb::list(value.attr("values")());
    }
    if (nb::isinstance<nb::list>(value) || nb::isinstance<nb::tuple>(value)) {
        return nb::list(value);
    }
    return nb::list(nb::object(value.attr("flat")));
}

/// How a value in an array of objects is given to DuckDB's reader.
enum class Given : std::uint8_t {
    as_is,     ///< the reader has a type for it and everything in it
    by_scalar, ///< once numpy's scalars are the Python values they hold
    as_text,   ///< the reader would keep it as its text, or never end reading it
};

/// The look at a value that says how it is given. Any depth is walked with a
/// stack. A container that holds itself has no end: the reader, which knows
/// nothing of it, would follow it until the process crashes.
class Look {
public:
    /// Look at a value and everything in it.
    /// @param value The value.
    /// @param classes The classes, which must outlive this.
    Look(nb::handle value, const Classes &classes) : classes_(&classes) {
        meet(value);
        while (given_ != Given::as_text && !left_.empty()) {
            const Step step = std::move(left_.back());
            left_.pop_back();
            if (step.leave) {
                around_.erase(step.container.ptr());
            } else {
                enter(step.container);
            }
        }
    }

    /// Return how it is given.
    [[nodiscard]] Given given() const { return given_; }

private:
    /// A container to enter, or to leave once what it holds is walked.
    struct Step {
        nb::object container;
        bool leave;
    };

    /// Take one value in: what it asks for, or that it is to be entered.
    void meet(nb::handle one) {
        if (!is_one_of(one, classes_->typed)) {
            given_ = held_by_scalar(one, *classes_).is_valid() ? Given::by_scalar : Given::as_text;
        } else if (holds_values(one, *classes_)) {
            left_.push_back({.container = nb::borrow(one), .leave = false});
        }
    }

    /// Meet the values of a container, once.
    void enter(const nb::object &container) {
        if (around_.contains(container.ptr())) {
            given_ = Given::as_text;
            return;
        }
        if (!walked_.insert(container.ptr()).second) {
            return;
        }
        around_.insert(container.ptr());
        left_.push_back({.container = container, .leave = true});
        for (const nb::handle item : values_in(container)) {
            meet(item);
            if (given_ == Given::as_text) {
                return;
            }
        }
    }

    const Classes *classes_;
    Given given_ = Given::as_is;
    std::vector<Step> left_;
    std::unordered_set<const void *> walked_;
    std::unordered_set<const void *> around_; ///< those that hold the one walked
};

/// A copy of a value with numpy's scalars in it, at any depth, replaced by the
/// Python values they hold. What was not a dict is a list, as DuckDB reads it.
class Copy {
public:
    /// Copy a value.
    /// @param value A value given `by_scalar`.
    /// @param classes The classes, which must outlive this.
    Copy(nb::handle value, const Classes &classes) : classes_(&classes), made_(of(value)) {
        while (!left_.empty()) {
            const Pair one = std::move(left_.back());
            left_.pop_back();
            fill(one);
        }
    }

    /// Return the copy.
    [[nodiscard]] const nb::object &made() const { return made_; }

private:
    /// A container and its copy, the first kept so that no other takes its
    /// address meanwhile.
    struct Pair {
        nb::object from;
        nb::object to;
    };

    /// Return a value's copy: a container's is empty until it is filled.
    nb::object of(nb::handle one) {
        if (!is_one_of(one, classes_->typed)) {
            return held_by_scalar(one, *classes_);
        }
        if (!holds_values(one, *classes_)) {
            return nb::borrow(one);
        }
        const auto [found, added] = copies_.try_emplace(one.ptr());
        if (added) {
            const bool is_dict = nb::isinstance<nb::dict>(one);
            found->second = {.from = nb::borrow(one),
                             .to = is_dict ? nb::object(nb::dict()) : nb::object(nb::list())};
            left_.push_back(found->second);
        }
        return found->second.to;
    }

    /// Fill a container's copy with the copies of what it holds.
    void fill(const Pair &one) {
        if (nb::isinstance<nb::dict>(one.from)) {
            auto to = nb::borrow<nb::dict>(one.to);
            for (const auto [key, value] : nb::borrow<nb::dict>(one.from)) {
                to[key] = of(value);
            }
            return;
        }
        auto to = nb::borrow<nb::list>(one.to);
        const bool is_array = is_one_of(one.from, classes_->array);
        for (const nb::handle item : is_array ? one.from.attr("tolist")() : one.from) {
            to.append(of(item));
        }
    }

    const Classes *classes_;
    std::vector<Pair> left_;
    std::unordered_map<const void *, Pair> copies_;
    nb::object made_; // last: made with the others
};

/// Make the objects of an array ones DuckDB's reader reads as they are. Those
/// it would keep as their text are replaced by that text: their own `__str__`
/// is the model's code, run here, where what it raises is the caller's, and not
/// by a thread of DuckDB's. numpy's scalars, among them in the reader's eyes,
/// are replaced by the Python values they hold.
/// @param column An array of objects, one dimension.
/// @return It, or a copy with the others in their place.
nb::object readable_objects(const nb::object &column) {
    const Classes classes = classes_now();
    nb::object made;
    std::size_t at = 0;
    for (const nb::handle value : column) {
        const Given given = Look(value, classes).given();
        if (given != Given::as_is) {
            if (!made.is_valid()) {
                made = column.attr("copy")();
            }
            made.attr("__setitem__")(at, given == Given::as_text ? nb::object(nb::str(value))
                                                                 : Copy(value, classes).made());
        }
        ++at;
    }
    return made.is_valid() ? made : column;
}

/// An array as DuckDB's reader takes it.
struct Readable {
    nb::object array;
    std::string kind;     ///< numpy's letter for its type's kind, before
    bool days = false;    ///< whether its values are days, kept as DATE
    bool objects = false; ///< whether it holds objects of any kind
};

/// Make an array one DuckDB's reader takes: text as objects, times in its
/// units, numbers in the machine's byte order.
/// @param numpy The module.
/// @param array The array.
/// @param listed The list or the tuple it was made of, or None.
Readable readable(const nb::object &numpy, nb::object array, const nb::object &listed) {
    Readable made{.array = std::move(array), .kind = {}};
    made.kind = nb::cast<std::string>(nb::str(nb::object(made.array.attr("dtype").attr("kind"))));
    if (made.kind == "M" || made.kind == "m") {
        std::tie(made.array, made.days) = in_duckdbs_unit(numpy, made.array, made.kind);
    }
    const nb::object type = made.array.attr("dtype");
    // Text of an array holds nothing else; a list's may stand beside numbers.
    made.objects = made.kind == "O" || (made.kind == "U" && !listed.is_none());
    if (made.kind == "U" || made.kind == "T") {
        // As Python's own text, which DuckDB reads as VARCHAR, never as an ENUM
        // of the batch's. Of a list, from the list: numpy wrote its NaN as text.
        made.array = listed.is_none() ? made.array.attr("astype")("O")
                                      : numpy.attr("asarray")(listed, nb::arg("dtype") = "O");
    } else if (!nb::cast<bool>(type.attr("isnative"))) {
        made.array = made.array.attr("astype")(type.attr("newbyteorder")("="));
    }
    return made;
}

/// Read what a method returned through numpy.
/// @param numpy The module.
/// @param returned What it returned.
/// @param rows The rows the method was given.
/// @param method The method.
/// @param registrar The connection.
/// @param masked Whether it is numpy's masked array: DuckDB's reader keeps a
///        masked value as missing, where `asarray` gives what is under the mask.
/// @return The answers.
Answers through_numpy(const nb::object &numpy, const nb::object &returned, std::size_t rows,
                      const Method &method, duckdb::DuckDBPyConnection &registrar, bool masked) {
    const bool listed = nb::isinstance<nb::list>(returned) || nb::isinstance<nb::tuple>(returned);
    if (listed) {
        check_items(method, returned, rows);
    }
    nb::object array = masked ? returned : nb::object(numpy.attr("asarray")(returned));
    const Shape shape = shape_of(array);
    check_shape(method, shape, rows);
    const Readable made = readable(numpy, std::move(array), listed ? returned : nb::none());
    if (!masked) {
        if (auto numbers = numbers_of(made.array, rows, method, registrar)) {
            return *std::move(numbers);
        }
    }
    auto outputs = outputs_of(method, shape.back());
    const nb::object columns = made.array.attr("T");
    nb::dict by_name;
    for (std::size_t at = 0; at < outputs.size(); ++at) {
        const std::string &output = outputs.at(at);
        const nb::object column =
            method.probabilities ? nb::object(columns.attr("__getitem__")(at)) : made.array;
        by_name[nb::str(output.data(), output.size())] =
            made.objects ? readable_objects(column) : column;
    }
    auto source = registered(by_name, method, registrar);
    std::string from = duckdb::SQLQuotedIdentifier::ToString(source->Name());
    if (made.days) {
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
/// @param listed The list, its items all values or all rows of one length.
/// @return Them; rows of several values have two sizes.
Table table_of(const nb::object &listed) {
    Table table;
    std::optional<std::size_t> width;
    for (const nb::handle value : nb::borrow<nb::list>(listed)) {
        nb::list row;
        if (nb::isinstance<nb::list>(value) || nb::isinstance<nb::tuple>(value)) {
            for (const nb::handle one : nb::borrow(value)) {
                row.append(given_or_none(one));
            }
            width = row.size();
        } else {
            row.append(given_or_none(value));
        }
        table.rows.append(nb::tuple(row));
    }
    table.shape.push_back(table.rows.size());
    if (width) {
        table.shape.push_back(*width);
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
    check_items(method, listed, rows);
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
                              reason.substr(0, reason.find('\n')), std::string(feed::answers_fix));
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
    // Its buffer is what is under the mask too.
    const bool masked = is_instance_of_loaded(returned, "numpy.ma", "MaskedArray");
    if (!masked) {
        if (auto numbers = numbers_of(returned, rows, method, registrar)) {
            return *std::move(numbers);
        }
    }
    const nb::object numpy = numpy_or_null();
    return numpy.is_valid() ? through_numpy(numpy, returned, rows, method, registrar, masked)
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
