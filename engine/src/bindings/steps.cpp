/// @file
/// `sq.Step` in Python: `src/sqlearn/_steps.py` hands each call here. A
/// Python step is wrapped in `PyStep`, a `step::Step` that calls the
/// object's own `to_learn`, `to_apply` and `after_learn` with the GIL taken
/// back, so the compositor builds its SQL as for a C++ step; `Learned` gives
/// what it learned as Python values outside and as expressions inside
/// `to_apply`. Every rule is the engine's: the bindings classify what Python
/// holds and convert it.
#include "bindings/steps.hpp"

#include "session/session.hpp"
#include "session/sources.hpp"

// After the session's own headers, which declare DuckDB's classes ahead:
// the compositor's header, read first, defines them, and include-what-you-use
// would then ask those headers to include DuckDB's (as bindings/session.cpp).
#include "bindings/expressions.hpp"
#include "bindings/guard.hpp"
#include "bindings/inputs.hpp"
#include "bindings/session.hpp"
#include "bindings/settings.hpp"
#include "bindings/sigint.hpp"
#include "bindings/warn.hpp"
#include "compose/compose.hpp"
#include "compose/diagnose.hpp"
#include "compose/plan.hpp"
#include "core/error.hpp"
#include "group/group.hpp"
#include "memory/memory.hpp"
#include "select/select.hpp"
#include "step/step.hpp"
#include "steps/onehot.hpp"
#include "steps/scale.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/type_visitor.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/client_properties.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/prepared_statement.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parallel/task_scheduler.hpp"
#include "duckdb_python/pyconnection/pyconnection.hpp"
#include "duckdb_python/python_objects.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>
// nanobind's casters for the arguments and the results, which the calls
// below use through templates, so no symbol of them is named here.
#include <nanobind/stl/optional.h>   // IWYU pragma: keep
#include <nanobind/stl/string.h>     // IWYU pragma: keep
#include <nanobind/stl/unique_ptr.h> // IWYU pragma: keep
#include <nanobind/stl/vector.h>     // IWYU pragma: keep

#include <algorithm>
#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <format>
#include <memory>
#include <mutex>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// How many bound learned values are alive, for the test that none leaks.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::size_t> live_learned{0};

/// The attribute of a Python step holding what it learned, a `Learned`.
constexpr const char *learned_attribute = "_sqlearn_learned";

/// Return a UTF-8 text as a Python str.
/// @param text The text.
/// @return The str.
nb::str py_str(std::string_view text) {
    return nb::str(text.data(), text.size());
}

/// Return a learned value as Python holds it: float, int, str, list, a zoned
/// timestamp in UTC, as duckdb-python converts a fetched value.
/// @param value The value.
/// @return Its Python value.
nb::object python_value(const duckdb::Value &value) {
    return duckdb::PythonObject::FromValue(value, value.type(), duckdb::ClientProperties());
}

/// Raise the engine's error as Python's AttributeError, so `hasattr` and
/// `getattr(..., default)` work on learned values.
/// @param error The engine's error.
[[noreturn]] void raise_attribute(const core::StepError &error) {
    const auto text = error.message();
    throw nb::attribute_error(text.c_str());
}

/// Return a learned name's value in one column's values.
/// @param values The column's values.
/// @param name The name.
/// @return The value, or null when the column learned no such name.
const duckdb::Value *find_value(const step::ColumnValues &values, std::string_view name) {
    const auto found =
        std::ranges::find(values.values, name, &std::pair<std::string, duckdb::Value>::first);
    return found == values.values.end() ? nullptr : &found->second;
}

/// Return the width of a text as Python's `len` counts it: its code points,
/// not the bytes of its UTF-8.
/// @param text UTF-8 text.
/// @return The number of code points.
std::size_t code_points(std::string_view text) {
    // A UTF-8 continuation byte is 10xxxxxx: every other byte starts a code point.
    constexpr unsigned char marker_bits = 0xC0;
    constexpr unsigned char continuation = 0x80;
    return static_cast<std::size_t>(std::ranges::count_if(text, [](const char byte) {
        return (static_cast<unsigned char>(byte) & marker_bits) != continuation;
    }));
}

/// Return the lines of a table, each cell left-aligned in its column (by
/// code points), two spaces between columns, no space at a line's end.
/// @param rows The rows, the header first; each as long as the header.
/// @return The table.
std::string table(const std::vector<std::vector<std::string>> &rows) {
    std::vector<std::size_t> widths;
    for (const auto &row : rows) {
        widths.resize(std::max(widths.size(), row.size()), 0);
        for (std::size_t i = 0; i < row.size(); ++i) {
            widths.at(i) = std::max(widths.at(i), code_points(row.at(i)));
        }
    }
    std::string out;
    for (const auto &row : rows) {
        std::string line;
        for (std::size_t i = 0; i < row.size(); ++i) {
            line += row.at(i);
            if (i + 1 < row.size()) {
                line += std::string(widths.at(i) - code_points(row.at(i)) + 2, ' ');
            }
        }
        while (!line.empty() && line.back() == ' ') {
            line.pop_back();
        }
        out += (out.empty() ? "" : "\n") + line;
    }
    return out;
}

/// A user's step frozen at learn (#126): what its `to_apply` gave on each
/// column it was applied to while `learn` finished, called with the real
/// values, and the settings that place those outputs. `apply` builds from
/// these trees alone, so it calls no code of the user's and a step changed
/// after `learn` (a global, its own setting, the clock) applies what it
/// learned. Immutable once made, so shared by copies of the step; pure C++,
/// so dropped anywhere.
struct Frozen {
    /// The columns it reads when it applies: those it learned on, or, for
    /// a step that learns nothing, those it was applied to.
    std::vector<std::string> columns;
    /// Each column's answer, by column, in the order given.
    std::vector<std::pair<std::string, step::Applied>> applied;
    /// The kind it learned as: how `apply` writes its values in.
    step::Kind kind = step::Kind::stable;
    bool learns = false;
    bool keep = false;
    std::optional<std::string> suffix;
};

/// A step's learned values as Python reads them: by name over every column
/// (`learned.center`, a dict keyed by column) and by column
/// (`learned["age"]`, whose names give Python values) outside a step; inside
/// `to_apply`, one column's names, each an expression (a LIST a list).
/// Counted while alive. Made and dropped with the GIL held.
class BoundLearned {
public:
    /// What it holds.
    enum class Kind : std::uint8_t {
        /// A step's values over every column.
        step,
        /// One column's values of a step's.
        column,
        /// One column's values inside `to_apply`, as Python objects.
        inside,
    };

    /// Return a step's learned values.
    /// @param step The step's name, for printing.
    /// @param values What it learned, by column.
    /// @return Them.
    /// @param learned_as The kind it learned as, for `apply`.
    /// @param frozen A user's step's answers frozen at learn; null for a
    ///     built-in step.
    /// @param created The names of the columns it created at learn
    ///     (`compose::Created`, #128).
    static BoundLearned of_step(std::string step, step::Values values,
                                std::optional<step::Kind> learned_as = std::nullopt,
                                std::shared_ptr<const Frozen> frozen = nullptr,
                                compose::CreatedNames created = {}) {
        BoundLearned learned(Kind::step);
        learned.step_ = std::move(step);
        learned.learned_as_ = learned_as;
        learned.values_ = std::make_shared<const step::Values>(std::move(values));
        learned.frozen_ = std::move(frozen);
        learned.created_ = std::make_shared<const compose::CreatedNames>(std::move(created));
        return learned;
    }

    /// Return one column's learned values as `to_apply` reads them.
    /// @param column The column's name, for printing.
    /// @param entries Each learned name and its Python object.
    /// @param read Where to write the last name read, for a diagnosis; none
    ///     when none is wanted.
    /// @return Them.
    static BoundLearned inside(std::string column,
                               std::vector<std::pair<std::string, nb::object>> entries,
                               std::shared_ptr<std::string> read) {
        BoundLearned learned(Kind::inside);
        learned.column_name_ = std::move(column);
        learned.entries_ = std::move(entries);
        learned.read_ = std::move(read);
        return learned;
    }

    BoundLearned(const BoundLearned &other)
        : kind_(other.kind_), step_(other.step_), values_(other.values_), column_(other.column_),
          column_name_(other.column_name_), entries_(other.entries_), read_(other.read_),
          learned_as_(other.learned_as_), frozen_(other.frozen_), created_(other.created_) {
        ++live_learned;
    }
    BoundLearned(BoundLearned &&other) noexcept
        : kind_(other.kind_), step_(std::move(other.step_)), values_(std::move(other.values_)),
          column_(other.column_), column_name_(std::move(other.column_name_)),
          entries_(std::move(other.entries_)), read_(std::move(other.read_)),
          learned_as_(other.learned_as_), frozen_(std::move(other.frozen_)),
          created_(std::move(other.created_)) {
        ++live_learned;
    }
    BoundLearned &operator=(const BoundLearned &) = delete;
    BoundLearned &operator=(BoundLearned &&) = delete;
    ~BoundLearned() { --live_learned; }

    /// Return the values, for `apply`.
    /// @return What the step learned, by column; null inside `to_apply`.
    [[nodiscard]] const std::shared_ptr<const step::Values> &values() const { return values_; }

    /// Return the kind the step learned as, for `apply` (`Learning::kinds`).
    /// @return It; none when not known.
    [[nodiscard]] std::optional<step::Kind> learned_as() const { return learned_as_; }

    /// Return a user's step's answers frozen at learn, for `apply`.
    /// @return Them; null for a built-in step, or one learned no answer.
    [[nodiscard]] const std::shared_ptr<const Frozen> &frozen() const { return frozen_; }

    /// Return the step's name as it learned.
    /// @return It.
    [[nodiscard]] const std::string &step_name() const { return step_; }

    /// Return the names of the columns the step created at learn.
    /// @return Them; empty when none, or not known.
    [[nodiscard]] compose::CreatedNames created() const {
        return created_ ? *created_ : compose::CreatedNames();
    }

    /// Return a learned name's value: a dict keyed by column for a step's,
    /// the Python value for a column's, the expression (or list) inside
    /// `to_apply`.
    /// @param name The name.
    /// @return It.
    /// @throws nanobind::attribute_error When nothing of that name was
    ///     learned.
    [[nodiscard]] nb::object get(std::string_view name) const {
        switch (kind_) {
        case Kind::step:
            if (auto found = over_columns(name)) {
                return *found;
            }
            break;
        case Kind::column:
            if (const duckdb::Value *value = find_value(values_->at(column_), name)) {
                return python_value(*value);
            }
            break;
        case Kind::inside:
            if (const nb::object *object = find_entry(name)) {
                if (read_) {
                    *read_ = name;
                }
                return *object;
            }
            break;
        }
        raise_attribute(step::nothing_learned(name, names()));
    }

    /// Return one column's learned values.
    /// @param column The column's name.
    /// @return Them.
    /// @throws nanobind::key_error When nothing was learned for the column.
    /// @throws nanobind::type_error For one column's values.
    [[nodiscard]] BoundLearned column(std::string_view column) const {
        if (kind_ != Kind::step) {
            throw nb::type_error("one column's learned values are read by name, as learned.<name>");
        }
        for (std::size_t at = 0; at < values_->size(); ++at) {
            if (values_->at(at).column == column) {
                BoundLearned learned(Kind::column);
                learned.step_ = step_;
                learned.values_ = values_;
                learned.column_ = at;
                return learned;
            }
        }
        std::string known;
        for (const auto &one : *values_) {
            known += (known.empty() ? "" : ", ") + one.column;
        }
        const auto text =
            std::format("nothing was learned for the column '{}'; the columns are: {}", column,
                        known.empty() ? "none" : known);
        throw nb::key_error(text.c_str());
    }

    /// Return the learned names, each once, in the order first learned.
    /// @return Them.
    [[nodiscard]] std::vector<std::string> names() const {
        std::vector<std::string> out;
        const auto add = [&out](const std::string &name) {
            if (std::ranges::find(out, name) == out.end()) {
                out.push_back(name);
            }
        };
        for (const step::ColumnValues *column : shown()) {
            for (const auto &entry : column->values) {
                add(entry.first);
            }
        }
        for (const auto &entry : entries_) {
            add(entry.first);
        }
        return out;
    }

    /// Return the values as a table, one row a column; or that the step
    /// learns nothing. The GIL must be held.
    /// @return The text.
    [[nodiscard]] std::string repr() const {
        const auto header = names();
        if (header.empty()) {
            return std::format("{} learns nothing.", step_.empty() ? "the step" : step_);
        }
        std::vector<std::vector<std::string>> rows;
        rows.emplace_back(std::vector<std::string>{"column"});
        rows.front().insert(rows.front().end(), header.begin(), header.end());
        for (const step::ColumnValues *column : shown()) {
            std::vector<std::string> row{column->column};
            for (const auto &name : header) {
                const duckdb::Value *value = find_value(*column, name);
                row.push_back(value == nullptr ? "" : repr_text(python_value(*value)));
            }
            rows.push_back(std::move(row));
        }
        if (kind_ == Kind::inside) {
            std::vector<std::string> row{column_name_};
            for (const auto &name : header) {
                const nb::object *object = find_entry(name);
                row.push_back(object == nullptr ? "" : printable(nb::str(*object)));
            }
            rows.push_back(std::move(row));
        }
        return table(rows);
    }

private:
    explicit BoundLearned(Kind kind) : kind_(kind) { ++live_learned; }

    /// Return the columns whose values are shown: every one for a step's,
    /// one for a column's, none inside `to_apply`.
    /// @return Them.
    [[nodiscard]] std::vector<const step::ColumnValues *> shown() const {
        std::vector<const step::ColumnValues *> out;
        if (kind_ == Kind::step) {
            for (const auto &column : *values_) {
                out.push_back(&column);
            }
        } else if (kind_ == Kind::column) {
            out.push_back(&values_->at(column_));
        }
        return out;
    }

    /// Return a name's value over every column, as a dict keyed by column.
    /// @param name The name.
    /// @return The dict, or nothing when no column learned it.
    [[nodiscard]] std::optional<nb::dict> over_columns(std::string_view name) const {
        nb::dict found;
        for (const auto &column : *values_) {
            if (const duckdb::Value *value = find_value(column, name)) {
                found[py_str(column.column)] = python_value(*value);
            }
        }
        if (found.size() == 0) {
            return std::nullopt;
        }
        return found;
    }

    /// Return a name's object inside `to_apply`.
    /// @param name The name.
    /// @return It, or null.
    [[nodiscard]] const nb::object *find_entry(std::string_view name) const {
        const auto found = std::ranges::find(entries_, name, &Entry::first);
        return found == entries_.end() ? nullptr : &found->second;
    }

    /// One learned name and its object inside `to_apply`.
    using Entry = std::pair<std::string, nb::object>;

    Kind kind_;
    std::string step_;
    std::shared_ptr<const step::Values> values_;
    std::size_t column_ = 0;
    std::string column_name_;
    std::vector<Entry> entries_;
    /// Inside `to_apply`, where the last name read is written, when asked.
    std::shared_ptr<std::string> read_;
    /// A step's: the kind it learned as, for `apply`.
    std::optional<step::Kind> learned_as_;
    /// A user's step's: its answers frozen at learn, for `apply`.
    std::shared_ptr<const Frozen> frozen_;
    /// The names of the columns the step created at learn; shared by copies.
    std::shared_ptr<const compose::CreatedNames> created_;
};

/// Return the name of a value's type, for a message.
/// @param value The value.
/// @return `list`, `int`, ...
std::string type_kind(nb::handle value) {
    return printable(nb::getattr(value.type(), "__name__"));
}

/// Return what follows "a" before a type's name: "n" before a vowel ("an
/// int"), else "".
/// @param type The name.
/// @return "n" or "".
std::string_view article(std::string_view type) {
    constexpr std::string_view vowels = "aeiouAEIOU";
    return !type.empty() && vowels.contains(type.front()) ? "n" : "";
}

/// Read an attribute of a step's as Python's `getattr(step, name, None)`
/// reads it (#126): an AttributeError is none; any other error, the user's
/// interrupt included, is thrown as Python raised it, for the caller to
/// name the step or let it stop. The GIL must be held.
/// @param object The step.
/// @param attribute The attribute.
/// @return It, or none when it is missing.
/// @throws nb::python_error What reading it raised, but an AttributeError.
nb::object attribute_or_none(nb::handle object, const char *attribute) {
    nb::object got = nb::steal(PyObject_GetAttrString(object.ptr(), attribute));
    if (!got.is_valid()) {
        if (!PyErr_ExceptionMatches(PyExc_AttributeError)) {
            throw nb::python_error();
        }
        PyErr_Clear();
        return nb::none();
    }
    return got;
}

/// Return a step's name, as a pipeline names a step given alone: its
/// `default_name()`, "step" for `sq.Step` itself (the old
/// `Step.default_name`), a subclass's own when it overrides it; "step" for an
/// object with none. What the method raises passes through unchanged, as
/// for its other methods.
/// @param step The step.
/// @return The name.
/// @throws core::StepError When `default_name()` gives no str, or text
///     UTF-8 cannot hold, naming the step's class (position 0: no chain
///     holds it yet).
std::string default_name(nb::handle step) {
    // As `default_name()`'s own raise, an error reading it passes through.
    const nb::object method = attribute_or_none(step, "default_name");
    if (method.is_none()) {
        return "step";
    }
    const nb::object given = method();
    const auto cls = type_kind(step);
    if (!nb::isinstance<nb::str>(given)) {
        const auto kind = type_kind(given);
        throw core::StepError(
            std::format("{}.default_name returned a{} {}, not a str.", cls, article(kind), kind),
            "a step's name labels the output keep adds and names the step in its errors.",
            "return a str, such as \"clip\".", cls, 0);
    }
    try {
        return utf8(given, "step's default name");
    } catch (const core::UserError &error) {
        throw core::StepError(std::format("{}.default_name returned text UTF-8 cannot hold.", cls),
                              error.why(), error.fix(), cls, 0);
    }
}

/// Say whether a callable takes a second positional argument, as the old
/// callable form's one argument (`lambda x: ...`) left `learned` out: a
/// signature with exactly one positional parameter takes one; any other, or
/// one Python cannot read, two.
/// @param function The callable.
/// @return Whether to pass `learned`.
bool takes_learned(nb::handle function) {
    const nb::module_ inspect = nb::module_::import_("inspect");
    nb::object signature;
    try {
        signature = inspect.attr("signature")(function);
    } catch (nb::python_error &e) {
        if (e.matches(PyExc_TypeError) || e.matches(PyExc_ValueError)) {
            return true;
        }
        throw;
    }
    const nb::object parameter = inspect.attr("Parameter");
    std::size_t positional = 0;
    for (const nb::handle one : signature.attr("parameters").attr("values")()) {
        const nb::object kind = one.attr("kind");
        if (kind.is(parameter.attr("VAR_POSITIONAL"))) {
            return true;
        }
        if (kind.is(parameter.attr("POSITIONAL_ONLY")) ||
            kind.is(parameter.attr("POSITIONAL_OR_KEYWORD"))) {
            ++positional;
        }
    }
    return positional != 1;
}

/// What a Python step declares of its kind (ADR 0075): its attributes
/// `static`, `dynamic`, `creates`, `keeps_inputs` and `copies_inputs`, read
/// from the instance, or from its class when the instance has none, so a
/// setting may decide them.
struct Declarations {
    std::optional<step::Kind> kind;
    bool both = false;
    std::optional<duckdb::LogicalType> creates;
    bool keeps_inputs = false;
    /// Whether `keeps_inputs` was given, not left unset.
    bool keeps_inputs_stated = false;
    bool copies_inputs = false;
};

/// Return the type a step's `creates` names: a DuckDB type, or its name,
/// parsed by DuckDB's own parser as DuckDB's built-in types. The GIL must be
/// held.
/// @param given The attribute's value.
/// @param cls The step's class's name, for a refusal.
/// @param name The step's name.
/// @return The type.
/// @throws core::StepError When it is neither, or names no type DuckDB has.
duckdb::LogicalType created_type(nb::handle given, const std::string &cls,
                                 const std::string &name) {
    const nb::object type = nb::module_::import_("duckdb").attr("sqltypes").attr("DuckDBPyType");
    if (!nb::isinstance<nb::str>(given) && !nb::isinstance(given, type)) {
        throw core::StepError(
            std::format("{}.creates is a{} {}, not a DuckDB type.", cls, article(type_kind(given)),
                        type_kind(given)),
            "creates is the type of the columns a dynamic step creates.",
            "give a DuckDB type, such as duckdb.sqltypes.INTEGER, or its name, such as "
            "\"INTEGER\".",
            name, 0);
    }
    const auto text = utf8(nb::str(given), "type's name");
    duckdb::LogicalType parsed;
    std::string why;
    try {
        parsed = duckdb::UnboundType::TryParseAndDefaultBind(text);
    } catch (const duckdb::Exception &error) {
        why = duckdb::ErrorData(error).RawMessage();
    }
    if (why.empty() && (parsed.id() == duckdb::LogicalTypeId::INVALID ||
                        duckdb::TypeVisitor::Contains(parsed, duckdb::LogicalTypeId::UNBOUND))) {
        why = std::format("DuckDB has no built-in type named \"{}\".", text);
    }
    if (!why.empty()) {
        throw core::StepError(std::format("{}.creates is '{}', which DuckDB does not read as a "
                                          "type.",
                                          cls, printable(nb::str(given))),
                              why,
                              "give a DuckDB type, such as duckdb.sqltypes.INTEGER, or the name "
                              "of one of DuckDB's built-in types, such as \"INTEGER\".",
                              name, 0);
    }
    return parsed;
}

/// The attribute of a step's own class holding its number, given when the
/// class is made (`step_class`): two classes of one name are two identities.
constexpr const char *identity_attribute = "_sqlearn_identity";

/// Return whether a value is exactly of a class, not a subclass of it.
/// @param value The value.
/// @param type The class.
/// @return Whether `type(value) is type`.
bool exactly(nb::handle value, nb::handle type) {
    return value.type().is(type);
}

/// The classes a plain value is exactly one of, looked up once a walk.
struct PlainTypes {
    nb::object none_type = nb::borrow(nb::none().type());
    std::vector<std::pair<const char *, nb::object>> named; // bool, int, ...
    nb::object decimal = nb::module_::import_("decimal").attr("Decimal");
    nb::object date = nb::module_::import_("datetime").attr("date");
    nb::object timedelta = nb::module_::import_("datetime").attr("timedelta");
    nb::object datetime = nb::module_::import_("datetime").attr("datetime");
    nb::object time = nb::module_::import_("datetime").attr("time");
    nb::object timezone = nb::module_::import_("datetime").attr("timezone");

    PlainTypes() {
        const nb::module_ builtins = nb::module_::import_("builtins");
        for (const char *name : {"bool", "int", "float", "str", "bytes"}) {
            named.emplace_back(name, builtins.attr(name));
        }
    }
};

/// Return whether a datetime or time value may be keyed by its repr: naive,
/// or with a `datetime.timezone` (whose repr holds no address); any other
/// tzinfo prints as its class does.
/// @param value The datetime or time.
/// @param types The plain classes.
/// @return Whether its repr is a fixed text.
bool plain_zone(nb::handle value, const PlainTypes &types) {
    const nb::object zone = value.attr("tzinfo");
    return zone.is_none() || exactly(zone, types.timezone);
}

/// Return a plain value's text for an identity, or nothing when the value is
/// not plain. Plain values are None, bool, int, float, str, bytes, Decimal,
/// datetime, date, time and timedelta, and sqlearn's own column selectors,
/// each of exactly its class (a subclass may print what it likes), by the
/// type's name and its `repr`. A selector's repr is its tree written out
/// with quoted names, so equal text means the same selection. The GIL must
/// be held.
/// @param value The value.
/// @param types The plain classes.
/// @return `<type>:<repr>`, or nothing.
std::optional<std::string> plain_leaf(nb::handle value, const PlainTypes &types) {
    if (value.is_none()) {
        return std::string("None");
    }
    for (const auto &[name, type] : types.named) {
        if (exactly(value, type)) {
            return std::string(name) + ":" + repr_text(value);
        }
    }
    if (exactly(value, types.decimal) || exactly(value, types.date) ||
        exactly(value, types.timedelta)) {
        // Bound first: MSVC converts no attribute accessor to a str.
        const nb::object type_name = value.type().attr("__name__");
        return printable(nb::str(nb::handle(type_name))) + ":" + repr_text(value);
    }
    if (exactly(value, types.datetime) || exactly(value, types.time)) {
        if (!plain_zone(value, types)) {
            return std::nullopt;
        }
        // Bound first: MSVC converts no attribute accessor to a str.
        const nb::object type_name = value.type().attr("__name__");
        return printable(nb::str(nb::handle(type_name))) + ":" + repr_text(value);
    }
    if (is_exact_selector(value)) {
        return "Selector:" + repr_text(value);
    }
    return std::nullopt;
}

/// The walk of `plain_identity`: a stack of what is left to write.
struct IdentityWalk {
    /// What to write next: a value, or (no value) a literal.
    struct Work {
        nb::object value;
        std::string text;
    };
    PlainTypes types;
    std::vector<Work> stack;
    std::unordered_map<const void *, std::size_t> seen;
    std::vector<nb::object> kept; // the containers walked stay alive
    std::string out;

    /// Write a value next.
    void push(nb::object value) { stack.push_back({std::move(value), {}}); }

    /// Write a literal next.
    void literal(std::string text) { stack.push_back({nb::object(), std::move(text)}); }

    /// Return a container's name: only exactly a tuple, list, dict or
    /// frozenset is one.
    static const char *container(nb::handle value) {
        if (PyTuple_CheckExact(value.ptr()) != 0) {
            return "tuple";
        }
        if (PyList_CheckExact(value.ptr()) != 0) {
            return "list";
        }
        if (PyDict_CheckExact(value.ptr()) != 0) {
            return "dict";
        }
        return PyFrozenSet_CheckExact(value.ptr()) != 0 ? "frozenset" : nullptr;
    }

    /// Return a container's items in the order they are written: a dict's
    /// keys and values alternately.
    static std::vector<nb::object> items_of(const nb::object &value, bool is_dict) {
        std::vector<nb::object> items;
        if (is_dict) {
            for (const auto &[key, held] : nb::borrow<nb::dict>(value)) {
                items.push_back(nb::borrow<nb::object>(key));
                items.push_back(nb::borrow<nb::object>(held));
            }
            return items;
        }
        for (const nb::handle item : nb::borrow<nb::object>(value)) {
            items.push_back(nb::borrow<nb::object>(item));
        }
        return items;
    }

    /// Write a frozenset's items when all are plain leaves, sorted.
    /// @return Whether it did.
    bool write_sorted_leaves(const std::vector<nb::object> &items) {
        std::vector<std::string> leaves;
        for (const nb::handle item : items) {
            auto leaf = plain_leaf(item, types);
            if (!leaf) {
                return false;
            }
            leaves.push_back(std::move(*leaf));
        }
        std::ranges::sort(leaves);
        for (const std::string &leaf : leaves) {
            out += leaf + ',';
        }
        out += ']';
        return true;
    }

    /// Open a container: write its name, and queue its items and its close.
    void open(const nb::object &value, const char *name) {
        seen.emplace(value.ptr(), seen.size());
        kept.push_back(value);
        out += std::string(name) + "[";
        const std::vector<nb::object> items = items_of(value, std::string_view(name) == "dict");
        if (std::string_view(name) == "frozenset" && write_sorted_leaves(items)) {
            return;
        }
        literal("]");
        for (std::size_t at = items.size(); at-- > 0;) {
            literal(",");
            push(items.at(at));
        }
    }

    /// Write the next thing.
    /// @return False when the value is not plain.
    bool step() {
        Work work = std::move(stack.back());
        stack.pop_back();
        if (!work.value.is_valid()) {
            out += work.text;
            return true;
        }
        if (const auto leaf = plain_leaf(work.value, types)) {
            out += *leaf;
            return true;
        }
        const char *name = container(work.value);
        if (name == nullptr) {
            return false;
        }
        if (const auto first = seen.find(work.value.ptr()); first != seen.end()) {
            out += "@" + std::to_string(first->second);
            return true;
        }
        open(work.value, name);
        return true;
    }

    /// Walk everything.
    /// @return False when a value is not plain.
    bool run() {
        while (!stack.empty()) {
            if (!step()) {
                return false;
            }
        }
        return true;
    }
};

/// Return a setting's identity: its value written out when it is made only
/// of plain values (`plain_leaf`) in exactly a tuple, list, dict or
/// frozenset, each container's class part of the text, so a list and a tuple
/// of the same items differ. Any other value, a class's own `repr` being no
/// promise of what it holds, has none. NaN settings are equal as an identity
/// (`repr` prints them alike), and `-0.0` differs from `0.0`. A container
/// met a second time, a cycle included, is written as a back-reference to
/// its first place. The walk keeps its own stack, so no depth of nesting
/// overflows the call stack (ADR 0098). A frozenset of plain leaves is
/// written in sorted order, one with containers in its iteration order (a
/// miss at worst, never a wrong answer). The GIL must be held.
/// @param root The setting's value.
/// @return The identity, or nothing when the value is not plain.
std::optional<std::string> plain_identity(nb::handle root) {
    IdentityWalk walk;
    walk.push(nb::borrow<nb::object>(root));
    return walk.run() ? std::optional<std::string>(std::move(walk.out)) : std::nullopt;
}

/// Return a step's class as its identity names it: its module, qualified
/// name and number. The GIL must be held.
/// @param cls The class.
/// @return `<module>.<qualname>#<number>`, no number for `sq.Step` itself.
std::string class_key(nb::handle cls) {
    const nb::object module_name = cls.attr("__module__");
    const nb::object qualified_name = cls.attr("__qualname__");
    std::string out = printable(nb::str(nb::handle(module_name))) + "." +
                      printable(nb::str(nb::handle(qualified_name)));
    const nb::object own = cls.attr("__dict__");
    if (nb::cast<bool>(own.attr("__contains__")(identity_attribute))) {
        // str() of the number, as a handle: nb::str of an object takes it as
        // a str already.
        const nb::object number = own.attr("__getitem__")(identity_attribute);
        out += "#" + printable(nb::str(nb::handle(number)));
    }
    return out;
}

/// Return a setting as the instance holds it under its parameter's name.
/// One held otherwise (kept as `self._mode`, a property, a slot) cannot be
/// read, so the step has no identity and is inspected each time, never
/// answered for another setting. sq.Step's own `__init__` holds `to_learn`
/// and `to_apply` only when given: absent, the class's method is the
/// setting, its default. The GIL must be held.
/// @param held The instance's `__dict__`.
/// @param one The `__init__` parameter.
/// @param own_init Whether `__init__` is sq.Step's own.
/// @return The value, or nothing when it cannot be read.
std::optional<nb::object> held_setting(const nb::object &held, nb::handle one, bool own_init) {
    const nb::object name = one.attr("name");
    if (nb::cast<bool>(held.attr("__contains__")(name))) {
        return held.attr("__getitem__")(name);
    }
    if (own_init && (name.equal(py_str("to_learn")) || name.equal(py_str("to_apply")))) {
        return one.attr("default");
    }
    return std::nullopt;
}

/// Return a Python step's identity: its class (`class_key`), and the
/// identity (`plain_identity`) of each `__init__` setting as the instance holds it under the
/// parameter's name; nothing when a setting is not held so
/// (`held_setting`), is not plain (`plain_identity`), may arrive through
/// `*args` or `**kwargs` (no parameter names where it is held), or Python
/// cannot read it. The GIL must be held.
/// @param object The step.
/// @return The identity, or nothing.
std::optional<std::string> identity_of(nb::handle object) {
    try {
        const nb::handle cls = object.type();
        std::string out = class_key(cls) + "(";
        const nb::module_ inspect = nb::module_::import_("inspect");
        const nb::object parameter = inspect.attr("Parameter");
        const nb::object held = nb::getattr(object, "__dict__", nb::dict());
        const nb::object init = cls.attr("__init__");
        const bool own_init =
            nb::getattr(init, "__module__", nb::none()).equal(py_str("sqlearn._steps")) &&
            nb::getattr(init, "__qualname__", nb::none()).equal(py_str("Step.__init__"));
        std::string_view separator;
        bool first = true;
        for (const nb::handle one :
             inspect.attr("signature")(init).attr("parameters").attr("values")()) {
            const nb::object kind = one.attr("kind");
            if (std::exchange(first, false)) {
                continue; // self
            }
            if (kind.is(parameter.attr("VAR_POSITIONAL")) ||
                kind.is(parameter.attr("VAR_KEYWORD"))) {
                // A setting given through *args or **kwargs has no parameter
                // naming where the instance holds it (#126).
                return std::nullopt;
            }
            const auto value = held_setting(held, one, own_init);
            const auto setting = value ? plain_identity(*value) : std::nullopt;
            if (!setting) {
                return std::nullopt;
            }
            out += std::exchange(separator, ", ");
            const nb::object parameter_name = one.attr("name");
            out += printable(nb::str(nb::handle(parameter_name))) + "=" + *setting;
        }
        return out + ')';
    } catch (nb::python_error &error) {
        if (!error.matches(PyExc_Exception) || error.matches(PyExc_MemoryError)) {
            throw; // KeyboardInterrupt and its kind stop it
        }
        return std::nullopt; // never remembered: inspected each time
    }
}

/// Which step's method is called, for a refusal that names it.
struct Caller {
    std::string_view method; ///< `to_learn`, `to_apply` or `after_learn`
    const void *object;      ///< the Python step, compared by identity alone
    std::string_view name;   ///< the step's name
};

/// A step's method ran sqlearn, or a query on its connection, while sqlearn
/// ran it (#126's G6): a stop, so no catch of a step's failures reads it as
/// the step's answer (an inspection would take it for a dynamic step); the
/// run's entry refuses it, naming the step and its position
/// (`refuse_reentered`).
class Reentered final : public core::Stop {
public:
    /// Say which method ran sqlearn.
    /// @param caller The step and its method.
    /// @param cause What the method raised; null when it returned.
    Reentered(const Caller &caller, std::exception_ptr cause)
        : core::Stop(cause != nullptr
                         ? std::move(cause)
                         : std::make_exception_ptr(std::runtime_error("a nested run refused"))),
          method_(caller.method), object_(caller.object), name_(caller.name) {}

    /// Return the method.
    /// @return Its name.
    [[nodiscard]] const std::string &method() const noexcept { return method_; }

    /// Return the Python step, for its identity alone.
    /// @return It.
    [[nodiscard]] const void *object() const noexcept { return object_; }

    /// Return the step's name.
    /// @return It.
    [[nodiscard]] const std::string &name() const noexcept { return name_; }

private:
    std::string method_;
    const void *object_;
    std::string name_;
};

/// Call a step's own Python method: a KeyboardInterrupt, a SystemExit or a
/// MemoryError it raises becomes `core::Stop`, which no catch of a step's
/// failures takes (an inspection would read it as a dynamic step), and
/// `guarded` raises it again as Python raised it; a call to sqlearn it made
/// that was refused, raised or caught, becomes `Reentered`. The GIL must be
/// held.
/// @param caller The step and its method.
/// @param call The call.
/// @return What it returns.
template <class Call> nb::object stoppable(const Caller &caller, const Call &call) {
    nb::object out;
    try {
        out = call();
    } catch (nb::python_error &error) {
        if (!error.matches(PyExc_Exception) || error.matches(PyExc_MemoryError)) {
            throw core::Stop(std::current_exception());
        }
        if (take_reentered(&error)) {
            throw Reentered(caller, std::current_exception());
        }
        throw;
    }
    if (take_reentered(nullptr)) {
        throw Reentered(caller, nullptr);
    }
    return out;
}

/// Return the first line of a Python exception's message, as `str` gives it,
/// never failing on it. The GIL must be held.
/// @param error The exception.
/// @return Its first line; Python's own words when its `str` raises.
std::string first_line_of(const nb::python_error &error) {
    std::string text;
    try {
        text = printable(nb::str(error.value()));
    } catch (nb::python_error &failed) {
        failed.restore();
        PyErr_Clear();
        return "<exception str() failed>";
    }
    return text.substr(0, text.find('\n'));
}

/// Turn what a step's own Python method raised into `step::Raised`, naming
/// the method, the type and the first line, the original kept for its
/// cause. The GIL must be held, and it is called while handling the error.
/// @param method The method: `to_learn`, `to_apply` or `after_learn`.
/// @param error What it raised, an `Exception` that stops nothing.
[[noreturn]] void raise_step(std::string method, const nb::python_error &error) {
    std::string type = printable(nb::getattr(error.type(), "__name__", py_str("Exception")));
    throw step::Raised(std::move(method), std::move(type), first_line_of(error),
                       std::current_exception());
}

/// Call one of a step's own Python methods (`stoppable`), turning an
/// ordinary exception it raises into `step::Raised`, so whoever calls the
/// step names it with its position. The GIL must be held.
/// @param caller The step and its method.
/// @param call The call.
/// @return What it returns.
template <class Call> nb::object raising(const Caller &caller, const Call &call) {
    try {
        return stoppable(caller, call);
    } catch (const nb::python_error &error) {
        raise_step(std::string(caller.method), error);
    }
}

/// Read what one of a step's own methods returned, so a failure while it is
/// read is the step's (#126): Python's error raised by the object returned
/// (a Mapping whose own iteration raises, an expression DuckDB's Python
/// cannot print) becomes `step::Raised` of the method, and sqlearn's refusal
/// of it (a name UTF-8 cannot hold, an expression past
/// `max_expression_depth`) a `StepError` naming the step, for whoever calls
/// the step to place; the user's interrupt stops as raised. The GIL must be
/// held.
/// @param caller The step and its method.
/// @param read The read.
/// @return What `read` returns.
template <class Read>
auto reading_answer(const Caller &caller, const Read &read) -> decltype(read()) {
    try {
        return read();
    } catch (const core::StepError &) {
        throw;
    } catch (const core::UserError &error) {
        throw core::StepError(error.what(), error.why(), error.fix(), std::string(caller.name), 0);
    } catch (const nb::python_error &error) {
        if (!error.matches(PyExc_Exception) || error.matches(PyExc_MemoryError)) {
            throw core::Stop(std::current_exception());
        }
        raise_step(std::string(caller.method), error);
    }
}

/// Return the call that builds a step as its `repr` prints it
/// (`step_repr`), for a report of sqlearn's bug: its class's name when a
/// setting's `repr` raises. The GIL must be held.
/// @param step The step.
/// @return The call.
std::string call_text(const nb::object &step);

/// Return why reading a step's attribute raised, as sqlearn reads it: a
/// kind or input declaration by its truth, `creates` as a DuckDB type, any
/// other (`to_learn`, `to_apply`, the learned values) by getattr alone.
/// @param attribute The attribute.
/// @return The Why.
std::string why_read(std::string_view attribute) {
    const std::string read =
        std::format("the step's own code raised it: sqlearn reads step.{} as getattr(step, '{}', "
                    "None) reads it",
                    attribute, attribute);
    if (attribute == "static" || attribute == "dynamic" || attribute == "keeps_inputs" ||
        attribute == "copies_inputs") {
        return read + ", then by its truth (bool()).";
    }
    if (attribute == "creates") {
        return read + ", then as a DuckDB type or its name.";
    }
    return read + ".";
}

/// Refuse a step whose attribute raised while sqlearn read it (#126): the
/// user's interrupt, a SystemExit or a MemoryError stops as raised
/// (`core::Stop`); any other error is the step's, its cause kept. Call it
/// while handling the error. The GIL must be held.
/// @param error What reading it raised.
/// @param attribute The attribute.
/// @param cls The step's class's name.
/// @param name The step's name.
/// @throws core::StepError At position 0, for the caller to place.
[[noreturn]] void refuse_read(const nb::python_error &error, const char *attribute,
                              const std::string &cls, const std::string &name) {
    if (!error.matches(PyExc_Exception) || error.matches(PyExc_MemoryError)) {
        throw core::Stop(std::current_exception());
    }
    std::string type = printable(nb::getattr(error.type(), "__name__", py_str("Exception")));
    std::throw_with_nested(core::StepError(
        std::format("{}.{} raised {} when read: {}.", cls, attribute, type, first_line_of(error)),
        why_read(attribute),
        std::format("correct the step's {} so that reading it does not raise.", attribute), name,
        0));
}

/// Return an attribute as read, for `declared_as`.
/// @param given It.
/// @return It.
nb::object as_read(const nb::object &given) {
    return given;
}

/// Read one of a step's declarations as Python's `getattr(step, name, None)`
/// reads it, then by its truth when asked: an attribute missing
/// (AttributeError) is none; the user's interrupt, a SystemExit or a
/// MemoryError raised while it is read stops as raised (`core::Stop`); a
/// call to sqlearn made meanwhile is left to `refusing_reentry`; any
/// other error, its own or its truth's (`bool()` of a numpy array of two
/// values), refuses the step, the error its cause (#126). The GIL must be
/// held.
/// @param object The step.
/// @param attribute The declaration.
/// @param cls The step's class's name.
/// @param name The step's name.
/// @param read The read: the attribute, then its truth if wanted.
/// @return What `read` gives.
/// @throws core::StepError When reading it raised, at position 0 for the
///     caller to place.
template <class Read>
auto declared_as(nb::handle object, const char *attribute, const std::string &cls,
                 const std::string &name, const Read &read) -> decltype(read(nb::object())) {
    try {
        return read(attribute_or_none(object, attribute));
    } catch (const nb::python_error &error) {
        refuse_read(error, attribute, cls, name);
    }
}

/// Return a step's declarations, read from the object. The GIL must be
/// held. `dynamic` true declares the step dynamic; else `static` given
/// declares it static when true, dynamic when false (the old `classify`).
/// Each is read as `declared_as` reads it.
/// @param object The step.
/// @param cls Its class's name.
/// @param name Its name.
/// @return Them.
/// @throws core::StepError When a declaration is not one, or reading it
///     raised.
Declarations declarations_of(nb::handle object, const std::string &cls, const std::string &name) {
    const auto truth = [&](const char *attribute) -> std::optional<bool> {
        return declared_as(object, attribute, cls, name, [&](const nb::object &given) {
            if (given.is_none()) {
                return std::optional<bool>();
            }
            const int is = PyObject_IsTrue(given.ptr());
            if (is < 0) {
                throw nb::python_error();
            }
            return std::optional<bool>(is == 1);
        });
    };
    Declarations out;
    const auto is_static = truth("static");
    const auto is_dynamic = truth("dynamic");
    out.both = is_static.value_or(false) && is_dynamic.value_or(false);
    if (is_dynamic.value_or(false)) {
        out.kind = step::Kind::dynamic;
    } else if (is_static) {
        out.kind = *is_static ? step::Kind::stable : step::Kind::dynamic;
    }
    const nb::object creates = declared_as(object, "creates", cls, name, as_read);
    if (!creates.is_none()) {
        out.creates = created_type(creates, cls, name);
    }
    const auto keeps = truth("keeps_inputs");
    out.keeps_inputs = keeps.value_or(false);
    out.keeps_inputs_stated = keeps.has_value();
    out.copies_inputs = truth("copies_inputs").value_or(false);
    return out;
}

/// A Python step as the compositor sees it: each of its methods called on
/// the Python object, the GIL taken back for the call (the compositor runs
/// with it released), its expressions bridged as G1's. Made and dropped with
/// the GIL held.
class PyStep final : public step::Step {
public:
    /// Wrap a Python step.
    /// @param object The step, an instance of `sq.Step`.
    explicit PyStep(nb::handle object)
        : object_(nb::borrow(object)), class_(type_kind(object)), name_(default_name(object)),
          settings_(settings_of(object)),
          to_learn_(declared_as(object, "to_learn", class_, name_, as_read)),
          to_apply_(declared_as(object, "to_apply", class_, name_, as_read)),
          two_(to_apply_.is_none() || takes_learned(to_apply_)),
          declarations_(declarations_of(object, class_, name_)) {}
    PyStep(const PyStep &) = delete;
    PyStep(PyStep &&) = delete;
    PyStep &operator=(const PyStep &) = delete;
    PyStep &operator=(PyStep &&) = delete;
    ~PyStep() override = default;

    [[nodiscard]] std::string name() const override { return name_; }

    [[nodiscard]] std::vector<std::string> inputs(const step::Schema &schema) const override {
        if (!settings_.cols) {
            std::vector<std::string> out;
            for (const auto &field : schema) {
                out.push_back(field.name);
            }
            return out;
        }
        return settings_.cols->resolve(step::selectable(schema));
    }

    [[nodiscard]] step::Learns to_learn(const step::Field &x) const override {
        const nb::gil_scoped_acquire acquire;
        const nb::object given = raising(caller("to_learn"), [&] { return to_learn_(column(x)); });
        return reading_answer(caller("to_learn"), [&] { return learns_of(given); });
    }

    [[nodiscard]] step::Applied to_apply(const step::Field &x,
                                         const step::Learned &learned) const override {
        const nb::gil_scoped_acquire acquire;
        const nb::object xs = column(x);
        if (to_apply_.is_none()) {
            return from_python(xs);
        }
        const nb::object given = two_ ? applied_with(x, xs, learned)
                                      : raising(caller("to_apply"), [&] { return to_apply_(xs); });
        return reading_answer(caller("to_apply"), [&] { return applied_of(given); });
    }

    void after_learn(const step::Values &values) const override {
        const nb::gil_scoped_acquire acquire;
        (void)raising(caller("after_learn"), [&] {
            return object_.attr("after_learn")(nb::cast(BoundLearned::of_step(name_, values)));
        });
    }

    [[nodiscard]] bool learns() const override { return !to_learn_.is_none(); }

    [[nodiscard]] bool keep() const override { return settings_.keep; }

    [[nodiscard]] std::optional<std::string> suffix() const override { return settings_.suffix; }

    [[nodiscard]] std::optional<step::Kind> declared() const override { return declarations_.kind; }

    [[nodiscard]] bool declares_both_kinds() const override { return declarations_.both; }

    [[nodiscard]] std::optional<duckdb::LogicalType> creates() const override {
        return declarations_.creates;
    }

    [[nodiscard]] bool keeps_inputs() const override { return declarations_.keeps_inputs; }

    [[nodiscard]] bool declares_keeps_inputs() const override {
        return declarations_.keeps_inputs_stated;
    }

    [[nodiscard]] bool copies_inputs() const override { return declarations_.copies_inputs; }

    [[nodiscard]] std::optional<select::Selector> cols() const override { return settings_.cols; }

    /// Return the step's identity, read when first asked: its class and the
    /// plain settings (`identity_of`).
    [[nodiscard]] std::optional<std::string> identity() const override {
        const nb::gil_scoped_acquire acquire;
        if (!identity_) {
            identity_ = identity_of(object_);
        }
        return *identity_;
    }

    /// A user's step: its failure is its own.
    [[nodiscard]] bool built_in() const override { return false; }

    /// The call its `repr` prints (`call_text`), read with the GIL taken.
    [[nodiscard]] std::string call() const override {
        const nb::gil_scoped_acquire acquire;
        return call_text(object_);
    }

    // The settings' call, the step's choice: none for a Python step.
    using step::Step::call;

private:
    /// Read what `to_learn` returned. The GIL must be held.
    /// @param given It.
    /// @return What to learn.
    /// @throws core::StepError When it is no mapping of names to expressions.
    [[nodiscard]] step::Learns learns_of(const nb::object &given) const {
        if (!is_mapping(given)) {
            throw core::StepError(
                std::format("{}.to_learn returned a{} {}, not a mapping.", class_,
                            article(type_kind(given)), type_kind(given)),
                "to_learn says what to learn from a column: each learned name and the aggregate "
                "computing it.",
                "return a dict, such as {'low': sq.agg.min(x)}.", name_, 0);
        }
        const nb::object type = expression_type();
        step::Learns learns;
        for (const auto &[key, value] : pairs_of(given)) {
            if (!nb::isinstance<nb::str>(key)) {
                throw core::StepError(std::format("{}.to_learn gave a name of type {}, not a str.",
                                                  class_, type_kind(key)),
                                      "each learned value is read by its name, as learned.<name>.",
                                      "name each learned value with a str.", name_, 0);
            }
            auto name = utf8(key, "learned name");
            if (!is_expression(value, type)) {
                throw core::StepError(
                    std::format("{}.to_learn gave '{}' as a{} {}, not an expression.", class_, name,
                                article(type_kind(value)), type_kind(value)),
                    "each learned value is an aggregate over the column, built as SQL.",
                    std::format("give an aggregate of x, such as {{'{}': sq.agg.min(x)}}.", name),
                    name_, 0);
            }
            learns.push_back({.name = std::move(name), .aggregate = from_python(value)});
        }
        return learns;
    }

    /// Read what `to_apply` returned. The GIL must be held.
    /// @param given It.
    /// @return The step's outputs.
    /// @throws core::StepError When it is no expression, mapping or pairs.
    [[nodiscard]] step::Applied applied_of(const nb::object &given) const {
        const nb::object type = expression_type();
        if (is_expression(given, type)) {
            return from_python(given);
        }
        if (!is_mapping(given) && !nb::isinstance<nb::list>(given) &&
            !nb::isinstance<nb::tuple>(given)) {
            throw core::StepError(
                std::format("{}.to_apply returned a{} {}, not an expression.", class_,
                            article(type_kind(given)), type_kind(given)),
                "to_apply builds the SQL that applies the step to a column.",
                "return one expression, a dict {label: expression}, or (label, expression) pairs.",
                name_, 0);
        }
        std::vector<step::Output> outputs;
        for (const auto &[label, expression] : pairs_of(given)) {
            if (!nb::isinstance<nb::str>(label) || !is_expression(expression, type)) {
                throw core::StepError(
                    std::format("{}.to_apply gave an output that is not a str label and an "
                                "expression.",
                                class_),
                    "each output is a label, \"\" for the column itself, and its expression.",
                    "return one expression, a dict {label: expression}, or (label, expression) "
                    "pairs.",
                    name_, 0);
            }
            outputs.push_back(
                {.label = utf8(label, "output label"), .expression = from_python(expression)});
        }
        return outputs;
    }

    /// Name one of the step's methods, for a refusal of a nested run.
    /// @param method The method.
    /// @return The step and the method.
    [[nodiscard]] Caller caller(std::string_view method) const {
        return {.method = method, .object = object_.ptr(), .name = name_};
    }

    /// Call `to_apply` once with a column's learned values: for a dynamic
    /// step, once known, each a Python value (`step::Learned::as_values`),
    /// so it may build its names and SQL from them; else each an expression
    /// (spec §4.2), a LIST a Python list. On references (while a chain
    /// learns), a step declared static that fails after reading a learned
    /// name needs what only learning knows (ADR 0075): `step::NeedsLearned`
    /// names it, for the caller to refuse with the step's position. The GIL
    /// must be held.
    /// @param x The column.
    /// @param xs Its expression.
    /// @param learned Its learned values.
    /// @return What `to_apply` gave.
    /// @throws step::NeedsLearned For a step declared static needing a
    ///     learned value.
    /// @throws step::Raised What `to_apply` raised.
    /// @throws core::Stop For the user's interrupt.
    [[nodiscard]] nb::object applied_with(const step::Field &x, const nb::object &xs,
                                          const step::Learned &learned) const {
        if (learned.as_values()) {
            return raising(caller("to_apply"),
                           [&] { return to_apply_(xs, inside_of(x, learned, true, nullptr)); });
        }
        auto read = std::make_shared<std::string>();
        // Handing the values over reads every one, which is no read of the
        // step's: only a name Python reads counts (`Learned::was_read`).
        try {
            nb::object applied = stoppable(caller("to_apply"), [&] {
                const nb::object given = inside_of(x, learned, false, read);
                learned.forget_reads();
                // Held until the next call, so the next call's objects are
                // new ones, never the same memory again: a step answering
                // by their identity (`hash()`, `id()`) answers otherwise on
                // the inspection's repeat, and is found nondeterministic
                // every time, not by the allocator's chance (#126).
                previous_ = nb::make_tuple(xs, given);
                return to_apply_(xs, given);
            });
            if (!read->empty()) {
                learned.note_read();
            }
            return applied;
        } catch (const nb::python_error &error) {
            if (!read->empty()) {
                learned.note_read();
            }
            const auto names = learned.names();
            const bool references = !names.empty() && learned.value(names.front()) == nullptr;
            if (references && declarations_.kind == step::Kind::stable && !read->empty()) {
                throw step::NeedsLearned(*read, error.matches(PyExc_TypeError));
            }
            raise_step("to_apply", error);
        }
    }

    /// Return one column's learned values as `to_apply` reads them: each an
    /// expression, a LIST a Python list; or, as values, each known one a
    /// Python value. The GIL must be held.
    /// @param x The column.
    /// @param learned Its learned values.
    /// @param values Give each known value as a Python value.
    /// @param read Where to write the last name read; none for none.
    /// @return A `Learned`.
    [[nodiscard]] static nb::object inside_of(const step::Field &x, const step::Learned &learned,
                                              bool values, std::shared_ptr<std::string> read) {
        std::vector<std::pair<std::string, nb::object>> entries;
        for (const auto &name : learned.names()) {
            const duckdb::Value *value = learned.value(name);
            if (value != nullptr && (values || value->type().id() == duckdb::LogicalTypeId::LIST)) {
                entries.emplace_back(name, python_value(*value));
            } else {
                entries.emplace_back(name, to_python(learned[name]));
            }
        }
        return nb::cast(BoundLearned::inside(x.name, std::move(entries), std::move(read)));
    }

    /// Return `duckdb.ColumnExpression` of a column. The GIL must be held.
    /// @param x The column.
    /// @return The expression.
    [[nodiscard]] static nb::object column(const step::Field &x) {
        return nb::module_::import_("duckdb").attr("ColumnExpression")(py_str(x.name));
    }

    nb::object object_;
    std::string class_;
    std::string name_;
    Settings settings_;
    nb::object to_learn_;
    nb::object to_apply_;
    bool two_ = true;
    Declarations declarations_;
    /// The identity, once read; nothing inside when the step has none.
    mutable std::optional<std::optional<std::string>> identity_;
    /// The column and learned values the last call on references was given
    /// (`applied_with`).
    mutable nb::object previous_;
};

/// A step whose every method is another step's own, for a wrapper to
/// change some of them.
class Forwarding : public step::Step {
public:
    Forwarding(const Forwarding &) = delete;
    Forwarding(Forwarding &&) = delete;
    Forwarding &operator=(const Forwarding &) = delete;
    Forwarding &operator=(Forwarding &&) = delete;
    ~Forwarding() override = default;

    [[nodiscard]] std::string name() const override { return inner_->name(); }

    [[nodiscard]] std::vector<std::string> inputs(const step::Schema &schema) const override {
        return inner_->inputs(schema);
    }

    [[nodiscard]] step::Learns to_learn(const step::Field &x) const override {
        return inner_->to_learn(x);
    }

    [[nodiscard]] step::Applied to_apply(const step::Field &x,
                                         const step::Learned &learned) const override {
        return inner_->to_apply(x, learned);
    }

    void check_learned(const step::Values &values) const override { inner_->check_learned(values); }

    [[nodiscard]] bool learns_exact_median() const override {
        return inner_->learns_exact_median();
    }

    void after_learn(const step::Values &values) const override { inner_->after_learn(values); }

    [[nodiscard]] bool learns() const override { return inner_->learns(); }

    [[nodiscard]] bool keep() const override { return inner_->keep(); }

    [[nodiscard]] std::optional<std::string> suffix() const override { return inner_->suffix(); }

    [[nodiscard]] std::optional<step::Kind> declared() const override { return inner_->declared(); }

    [[nodiscard]] bool declares_both_kinds() const override {
        return inner_->declares_both_kinds();
    }

    void refuse_own_settings(std::string_view step) const override {
        inner_->refuse_own_settings(step);
    }

    [[nodiscard]] std::optional<duckdb::LogicalType> creates() const override {
        return inner_->creates();
    }

    [[nodiscard]] bool keeps_inputs() const override { return inner_->keeps_inputs(); }

    [[nodiscard]] bool declares_keeps_inputs() const override {
        return inner_->declares_keeps_inputs();
    }

    [[nodiscard]] bool copies_inputs() const override { return inner_->copies_inputs(); }

    [[nodiscard]] duckdb::LogicalType kept_type(const step::Field &x) const override {
        return inner_->kept_type(x);
    }

    [[nodiscard]] std::optional<select::Selector> cols() const override { return inner_->cols(); }

    [[nodiscard]] std::optional<std::string> identity() const override {
        return inner_->identity();
    }

    [[nodiscard]] std::optional<std::string>
    call(std::span<const std::pair<std::string, std::string>> settings) const override {
        return inner_->call(settings);
    }

    [[nodiscard]] std::string call() const override { return inner_->call(); }

    [[nodiscard]] bool built_in() const override { return inner_->built_in(); }

protected:
    /// Forward to a step.
    /// @param inner The step.
    explicit Forwarding(std::unique_ptr<step::Step> inner) : inner_(std::move(inner)) {}

private:
    std::unique_ptr<step::Step> inner_;
};

/// Return the columns a step learned on as the data holds them: in the
/// data's order, then any the data lacks, so the compositor refuses them,
/// naming the step.
/// @param columns The columns it learned on.
/// @param schema The data's columns.
/// @return Them.
std::vector<std::string> learned_on(const std::vector<std::string> &columns,
                                    const step::Schema &schema) {
    std::vector<std::string> out;
    for (const auto &field : schema) {
        if (std::ranges::find(columns, field.name) != columns.end()) {
            out.push_back(field.name);
        }
    }
    for (const auto &column : columns) {
        if (std::ranges::find(schema, column, &step::Field::name) == schema.end()) {
            out.push_back(column);
        }
    }
    return out;
}

/// A step applied to the columns it learned on: `inputs` gives those the data
/// holds, in the data's order, and every other method is the step's own.
class LearnedOn final : public Forwarding {
public:
    /// Restrict a step to columns.
    /// @param inner The step.
    /// @param columns The columns it learned on.
    LearnedOn(std::unique_ptr<step::Step> inner, std::vector<std::string> columns)
        : Forwarding(std::move(inner)), columns_(std::move(columns)) {}
    LearnedOn(const LearnedOn &) = delete;
    LearnedOn(LearnedOn &&) = delete;
    LearnedOn &operator=(const LearnedOn &) = delete;
    LearnedOn &operator=(LearnedOn &&) = delete;
    ~LearnedOn() override = default;

    /// The columns it learned on, in the data's order, then any the data
    /// lacks, so the compositor refuses them, naming the step.
    [[nodiscard]] std::vector<std::string> inputs(const step::Schema &schema) const override {
        return learned_on(columns_, schema);
    }

    /// The columns it learned on, by name: those it reads.
    [[nodiscard]] std::optional<select::Selector> cols() const override {
        return select::Selector::cols(columns_);
    }

private:
    std::vector<std::string> columns_;
};

/// A user's step as `apply` sees it once learned (#126): built from what
/// it gave when `learn` finished (`Frozen`), never from the Python object,
/// so `apply` calls no code of the user's. Its outputs are the trees kept,
/// bound against the data given: a column retyped or missing is refused by
/// the compositor, naming the step, and a tree is never decided again.
class FrozenStep final : public step::Step {
public:
    /// Rebuild a step from its frozen answers.
    /// @param name Its name.
    /// @param frozen What it gave at learn.
    FrozenStep(std::string name, std::shared_ptr<const Frozen> frozen)
        : name_(std::move(name)), frozen_(std::move(frozen)) {}
    FrozenStep(const FrozenStep &) = delete;
    FrozenStep(FrozenStep &&) = delete;
    FrozenStep &operator=(const FrozenStep &) = delete;
    FrozenStep &operator=(FrozenStep &&) = delete;
    ~FrozenStep() override = default;

    [[nodiscard]] std::string name() const override { return name_; }

    /// The columns it was frozen on, as `LearnedOn` gives them.
    [[nodiscard]] std::vector<std::string> inputs(const step::Schema &schema) const override {
        return learned_on(frozen_->columns, schema);
    }

    /// Never asked: a frozen step only applies.
    [[nodiscard]] step::Learns to_learn(const step::Field &x) const override {
        throw core::Error(std::format("the step frozen at learn was asked to learn '{}'", x.name),
                          "apply builds from what it gave when learn finished",
                          core::report_line());
    }

    /// A copy of the tree kept for the column, found as DuckDB finds a
    /// column, whatever its case; the learned values given are not read.
    [[nodiscard]] step::Applied to_apply(const step::Field &x,
                                         const step::Learned &learned) const override {
        (void)learned;
        const duckdb::Identifier asked(x.name);
        for (const auto &[column, applied] : frozen_->applied) {
            if (asked == duckdb::Identifier(column)) {
                return step::copied(applied);
            }
        }
        throw core::Error(std::format("the step frozen at learn kept no answer for '{}'", x.name),
                          "learn keeps one for each column it applies the step to",
                          core::report_line());
    }

    [[nodiscard]] bool learns() const override { return frozen_->learns; }

    [[nodiscard]] bool keep() const override { return frozen_->keep; }

    [[nodiscard]] std::optional<std::string> suffix() const override { return frozen_->suffix; }

    /// The kind it learned as, so `apply` inspects nothing.
    [[nodiscard]] std::optional<step::Kind> declared() const override { return frozen_->kind; }

    [[nodiscard]] std::optional<select::Selector> cols() const override {
        return select::Selector::cols(frozen_->columns);
    }

    /// A user's step: its failure is its own.
    [[nodiscard]] bool built_in() const override { return false; }

private:
    std::string name_;
    std::shared_ptr<const Frozen> frozen_;
};

/// The engine's own step, built from a Python step's settings: every method
/// is the C++ step's, but `call`, read from the Python step as its `repr`
/// prints it, only when asked (a report of sqlearn's bug). Made and dropped
/// with the GIL held.
class Native final : public Forwarding {
public:
    /// Hold the engine's own step beside the Python step it was built from.
    /// @param object The Python step.
    /// @param inner The engine's own step.
    Native(nb::handle object, std::unique_ptr<step::Step> inner)
        : Forwarding(std::move(inner)), object_(nb::borrow(object)) {}
    Native(const Native &) = delete;
    Native(Native &&) = delete;
    Native &operator=(const Native &) = delete;
    Native &operator=(Native &&) = delete;
    ~Native() override = default;

    /// The call its `repr` prints (`call_text`), read with the GIL taken.
    [[nodiscard]] std::string call() const override {
        const nb::gil_scoped_acquire acquire;
        return call_text(object_);
    }

    // The settings' call, the C++ step's own.
    using Forwarding::call;

private:
    nb::object object_;
};

/// Return a Python step as the compositor sees it: the engine's own step its
/// class names, or its own methods called (`PyStep`). Made and dropped with
/// the GIL held.
/// @param object The step.
/// @param columns The columns it learned on, which it reads when it applies;
///     nothing to resolve `cols` against the data.
/// @return The step.
std::unique_ptr<step::Step> as_step(nb::handle object,
                                    std::optional<std::vector<std::string>> columns) {
    std::unique_ptr<step::Step> out;
    if (const auto kind = native_kind(object)) {
        out = std::make_unique<Native>(object, native_step(object, *kind));
    } else {
        out = std::make_unique<PyStep>(object);
    }
    if (columns) {
        return std::make_unique<LearnedOn>(std::move(out), *std::move(columns));
    }
    return out;
}

/// Call `work`, placing a `StepError` that names no position (raised while
/// a step is wrapped, as its declarations are read) at the step's position
/// in the chain, its text saying it, what it carries nested kept (#126).
/// @param position The step's position, from 1.
/// @param work The work.
/// @return What `work` returns.
/// @throws core::StepError Naming the step and `position`.
template <class Work> auto placed(int position, const Work &work) -> decltype(work()) {
    try {
        return work();
    } catch (const core::StepError &error) {
        if (error.position() != 0) {
            throw;
        }
        core::StepError again(std::format("{} (step {}): {}", error.step(), position, error.what()),
                              error.why(), error.fix(), error.step(), position);
        const auto *nested = dynamic_cast<const std::nested_exception *>(&error);
        if (nested == nullptr || nested->nested_ptr() == nullptr) {
            throw again;
        }
        try {
            std::rethrow_exception(nested->nested_ptr());
        } catch (...) {
            std::throw_with_nested(std::move(again));
        }
    }
}

/// The lock every `learn` and `apply` holds from its read to its last call
/// on the session's connection: duckdb-python refuses a connection used by
/// two threads at once instead of waiting, so sqlearn's own runs wait for
/// each other here. The same thread never asks twice: a step's method
/// asking is refused before it (`refuse_inside_run`).
/// @return The process's one lock.
std::mutex &runs() {
    static std::mutex lock;
    return lock;
}

/// Hold `runs()`, waited for with the GIL released, so a thread holding the
/// lock can always take the GIL back, and mark the thread as running sqlearn
/// (`InsideRun`). A step's method on the same thread asking for it again is
/// refused first (`refuse_inside_run`), before anything is locked; another
/// thread waits. Made and dropped with the GIL held.
class RunLock {
public:
    RunLock() : lock_(runs(), std::defer_lock) {
        refuse_inside_run();
        {
            const nb::gil_scoped_release release;
            lock_.lock();
        }
        inside_.emplace();
    }
    RunLock(const RunLock &) = delete;
    RunLock(RunLock &&) = delete;
    RunLock &operator=(const RunLock &) = delete;
    RunLock &operator=(RunLock &&) = delete;
    ~RunLock() = default;

private:
    std::unique_lock<std::mutex> lock_;
    std::optional<InsideRun> inside_; // after the lock, so dropped before it
};

/// Run work that calls a step's own code outside its methods (its name, its
/// declarations, its attributes read), so that a call to sqlearn it made and
/// that was refused is the error raised, whatever the code made of it (an
/// attribute read that failed reads as "not learned"). The GIL must be held.
/// @param work The work.
/// @return What it returns.
template <class Work> decltype(auto) refusing_reentry(const Work &work) {
    try {
        return work();
    } catch (...) {
        refuse_if_reentered();
        throw;
    }
}

/// Return a step's name for a refusal, never failing on it: "step" when its
/// `default_name` fails (and a call to sqlearn it made, refused, forgotten).
/// The GIL must be held.
/// @param step The step.
/// @return Its name.
std::string name_for_refusal(nb::handle step) {
    try {
        return default_name(step);
    } catch (nb::python_error &error) {
        if (!error.matches(PyExc_Exception) || error.matches(PyExc_MemoryError)) {
            throw; // the user's interrupt stops the refusal too
        }
    } catch (const core::UserError &) { // NOLINT(bugprone-empty-catch): named "step" below
    }
    (void)take_reentered(nullptr);
    return "step";
}

/// Run work that reads one step's own code outside its methods, as
/// `refusing_reentry`, naming the step and its position when that code ran
/// sqlearn, whether the refusal was let through or caught. The GIL must be
/// held.
/// @param step The step.
/// @param position Its position, from 1.
/// @param work The work.
/// @return What it returns.
/// @throws core::StepError When its code ran sqlearn.
template <class Work> auto refusing_reentry(nb::handle step, int position, const Work &work) {
    try {
        auto out = work();
        if (take_reentered(nullptr)) {
            throw reentered_reading_error(name_for_refusal(step), position);
        }
        return out;
    } catch (...) {
        // Its own refusal above found the flag taken; any other error, such
        // as "not learned" after an attribute read that failed, gives way.
        if (take_reentered(nullptr)) {
            std::throw_with_nested(reentered_reading_error(name_for_refusal(step), position));
        }
        throw;
    }
}

/// Refuse a run whose step's method ran sqlearn, naming the step by its
/// position among `steps` (the first, when it is none of them), what the
/// method raised its cause. The GIL must be held.
/// @param reentered What the step's method did.
/// @param steps The run's steps, in order.
/// @throws core::StepError Always.
[[noreturn]] void refuse_reentered(const Reentered &reentered, const nb::list &steps) {
    int position = 1;
    for (int at = 1; const nb::handle step : steps) {
        if (step.ptr() == reentered.object()) {
            position = at;
            break;
        }
        ++at;
    }
    auto error = reentered_error(reentered.name(), position, reentered.method());
    try {
        std::rethrow_exception(reentered.inner());
    } catch (...) {
        std::throw_with_nested(std::move(error));
    }
}

/// Read what a step learned, kept on it by `learn`.
/// @param step The step.
/// @return Its learned values, or null before `learn`.
const BoundLearned *learned_of(nb::handle step) {
    // Read as a declaration is (#126): an error reading it is the step's,
    // never "not learned"; its name is asked only then.
    nb::object held;
    try {
        held = attribute_or_none(step, learned_attribute);
    } catch (const nb::python_error &error) {
        refuse_read(error, learned_attribute, type_kind(step), default_name(step));
    }
    if (held.is_none() || !nb::isinstance<BoundLearned>(held)) {
        return nullptr;
    }
    return &nb::cast<const BoundLearned &>(held);
}

/// Refuse a step that learns and has not learned.
/// @param name The step's name.
/// @param position Its position in the chain applied, from 1; none when
///     `.learned` was read, which no chain asks.
[[noreturn]] void refuse_not_learned(const std::string &name, std::optional<int> position) {
    const std::string who = position ? std::format("{} (step {})", name, *position) : name;
    throw core::StepError(std::format("{} has not learned yet.", who),
                          position ? "apply writes in the values learn computes."
                                   : ".learned holds the values learn computes.",
                          std::format("{}.learn(data) first.", name), name, position.value_or(1));
}

/// The largest row group suggested: what the Gram benchmark wrote at 200
/// columns (docs/benchmarks/gram-streaming.md).
constexpr std::int64_t row_group_rows = 20'000;

/// The fewest rows a row group is suggested, and the step suggestions round
/// down to.
constexpr std::int64_t row_group_step = 1'000;

/// What the Parquet files an input reads hold at their widest: the largest
/// row group's bytes uncompressed, every column it holds, and its rows.
struct RowGroups {
    std::uint64_t widest = 0;
    std::int64_t rows = 0;
};

/// Return a count with its thousands grouped, as `f"{rows:,}"` writes it.
/// @param count The count.
/// @return For example `"3,000,000"`.
std::string grouped(std::int64_t count) {
    const std::string digits = std::to_string(count);
    std::string out;
    const std::size_t sign = digits.starts_with('-') ? 1 : 0;
    for (std::size_t i = 0; i < digits.size(); ++i) {
        if (i > sign && (digits.size() - i) % 3 == 0) {
            out += ',';
        }
        out += digits.at(i);
    }
    return out;
}

/// Return the widest row group of the Parquet files an input reads: the
/// local files DuckDB's readers read, as #115's sources list them from the
/// bound plan (`session::resolve`), their metadata by `parquet_metadata`,
/// the files a parameter, never the statement's text. Only after a failure.
/// @param con The connection, its lock held.
/// @param sql The input's query.
/// @return The widest row group, or none when the input reads no local file,
///     or a file whose metadata DuckDB cannot read as Parquet.
std::optional<RowGroups> widest_row_group(duckdb::Connection &con, const std::string &sql) {
    const auto resolved = session::resolve(*con.context, sql);
    if (resolved.files.empty()) {
        return std::nullopt;
    }
    duckdb::vector<duckdb::Value> files;
    files.reserve(resolved.files.size());
    for (const std::string &file : resolved.files) {
        files.emplace_back(file);
    }
    const auto prepared =
        con.Prepare("SELECT max(size)::UBIGINT, arg_max(rows, size)::BIGINT FROM (SELECT "
                    "sum(total_uncompressed_size) AS size, any_value(row_group_num_rows) AS rows "
                    "FROM parquet_metadata($1) GROUP BY file_name, row_group_id)");
    if (prepared->HasError()) {
        return std::nullopt;
    }
    duckdb::vector<duckdb::Value> values;
    values.push_back(duckdb::Value::LIST(duckdb::LogicalType::VARCHAR, std::move(files)));
    const auto result = prepared->Execute(values);
    if (result->HasError()) {
        con.context->ClearInterrupt();
        return std::nullopt;
    }
    const auto chunk = result->Fetch();
    if (!chunk || chunk->size() != 1 || chunk->GetValue(0, 0).IsNull()) {
        return std::nullopt;
    }
    return RowGroups{.widest = chunk->GetValue(0, 0).GetValue<std::uint64_t>(),
                     .rows = chunk->GetValue(1, 0).GetValue<std::int64_t>()};
}

/// The facts of the connection a message's fixes are written for, read
/// after the failure.
struct Room {
    std::uint64_t threads = 1;
    std::uint64_t limit = 0;
    std::optional<RowGroups> groups;
};

/// Read the threads, the memory limit and the input's widest row group on
/// the session's connection. The GIL must be held; it is released while
/// DuckDB reads.
/// @param con The connection.
/// @param sql The input's query.
/// @return Them.
Room room_of(const std::shared_ptr<duckdb::DuckDBPyConnection> &con, const std::string &sql) {
    const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
    auto &connection = con->con.GetConnection();
    const nb::gil_scoped_release release;
    Room room;
    room.threads = duckdb::TaskScheduler::GetScheduler(*connection.context).NumberOfThreads();
    room.limit = session::memory_limit(*connection.context);
    room.groups = widest_row_group(connection, sql);
    return room;
}

/// Join fixes as the old messages did: `a, b, or c`; one alone as it is.
/// @param fixes The fixes, at least one.
/// @return Them, joined.
std::string joined(const std::vector<std::string> &fixes) {
    std::string out;
    for (std::size_t at = 0; at < fixes.size(); ++at) {
        if (at > 0) {
            out += at + 1 == fixes.size() ? ", or " : ", ";
        }
        out += fixes.at(at);
    }
    return out;
}

/// Return what ran out of memory and why, before the row groups' sentence:
/// the steps learning in the failed run named (all of them, as DuckDB's
/// error names no stage; "a step" when none is known), the median blamed
/// only when one of them sorts; or the steps applying.
/// @param failed What ran out of memory.
/// @param chain The chain, to name the steps.
/// @return The what and the why.
std::pair<std::string, std::string> memory_what_why(const compose::OutOfMemory &failed,
                                                    std::span<const step::Step *const> chain) {
    if (failed.applying()) {
        return {"DuckDB ran out of memory while applying the steps.",
                "DuckDB's memory_limit is too small for the data and its steps."};
    }
    std::vector<std::string> named;
    for (const std::size_t index : failed.learning()) {
        if (index < chain.size()) {
            named.push_back(
                std::format("'{}' (step {})", chain.subspan(index, 1).front()->name(), index + 1));
        }
    }
    std::string where = "a step";
    if (named.size() == 1) {
        where = "step " + named.front();
    } else if (!named.empty()) {
        where = "one of the steps " + named.front();
        for (std::size_t at = 1; at < named.size(); ++at) {
            where += ", " + named.at(at);
        }
    }
    std::string why = failed.sorts()
                          ? "an exact median or quantile sorts its column, and DuckDB's "
                            "memory_limit is too small for it (docs/benchmarks/median-reach.md)."
                          : std::format("DuckDB's memory_limit is too small for what {}.",
                                        named.size() > 1 ? "the steps learn" : "the step learns");
    return {std::format("DuckDB ran out of memory while learning {}.", where), std::move(why)};
}

/// Return the fixes of memory and threads for the connection: more memory by
/// `sq.set_config(memory=...)` on sqlearn's own, by `SET memory_limit` on
/// one the user passed; fewer threads, left out at one thread.
/// @param users Whether the user passed the connection.
/// @param threads Its threads.
/// @return The fixes.
std::vector<std::string> memory_fixes(bool users, std::uint64_t threads) {
    std::vector<std::string> fixes;
    if (users) {
        fixes.emplace_back("give DuckDB more memory with SET memory_limit = '...' on the "
                           "connection passed to sq.set_config(connection=...)");
    } else {
        fixes.emplace_back("give DuckDB more memory with sq.set_config(memory=...), whose half "
                           "is the memory_limit of sqlearn's own connection");
    }
    if (threads > 1) {
        fixes.emplace_back(users ? "run it on fewer threads with SET threads = 1 on that connection"
                                 : "run it on fewer threads by passing a connection with SET "
                                   "threads = 1 to sq.set_config(connection=...)");
    }
    return fixes;
}

/// The share of the limit a thread's row group may take before the row
/// groups are named: half (the old `_row_groups`).
constexpr double row_group_share = 0.5;

/// The share of the limit a suggested row group takes on each thread: a
/// quarter.
constexpr double suggested_share = 0.25;

/// Return the row groups' sentence and fix when the input reads Parquet files
/// whose widest row group, uncompressed, times the threads is over half the
/// limit (DuckDB reads one row group at a time on each thread, holding every
/// column it reads, issue #68); none otherwise.
/// @param room The connection's threads, limit and the input's row groups.
/// @return The sentence the why gains and the fix, or none.
std::optional<std::pair<std::string, std::string>> row_group_hint(const Room &room) {
    const auto &groups = room.groups;
    if (!groups || room.limit >= memory::unlimited || groups->widest == 0) {
        return std::nullopt;
    }
    const double threads = static_cast<double>(room.threads);
    const double limit = static_cast<double>(room.limit);
    const double widest = static_cast<double>(groups->widest);
    if (widest * threads <= limit * row_group_share) {
        return std::nullopt;
    }
    // Rows a group so that each thread's group fits in a quarter of the limit.
    const double fit =
        static_cast<double>(groups->rows) * limit * suggested_share / (widest * threads);
    const auto rounded = (static_cast<std::int64_t>(fit) / row_group_step) * row_group_step;
    const auto suggest = std::max(row_group_step, std::min(row_group_rows, rounded));
    const std::string each = room.threads == 1
                                 ? std::string("one thread reads")
                                 : std::format("each of {} threads reads", room.threads);
    return std::pair{
        std::format(" DuckDB reads a Parquet file one row group at a time on each thread, "
                    "holding every column it reads, and the file's largest row group is {} "
                    "uncompressed ({} rows): {} one within a memory_limit of {}.",
                    memory::megabytes(groups->widest), grouped(groups->rows), each,
                    memory::megabytes(room.limit)),
        std::format("write the file with smaller row groups, such as COPY (FROM 'data.parquet') "
                    "TO 'smaller.parquet' (FORMAT parquet, ROW_GROUP_SIZE {})",
                    suggest)};
}

/// Refuse what ran out of memory (ADR 0078, the old `_out_of_memory` and
/// `applying_out_of_memory`): what (`memory_what_why`), why, with the
/// Parquet files' row groups when they are too wide (`row_group_hint`), and
/// the fixes for the connection (`memory_fixes`), the row groups', and
/// `approx=True` only when a step learning sorts for an exact median; then
/// DuckDB's first line.
/// The GIL must be held.
/// @param failed What ran out of memory.
/// @param chain The chain, to name the steps.
/// @param con The connection it ran on.
/// @param sql The input's query, for its files.
/// @throws core::UserError Always.
[[noreturn]] void refuse_out_of_memory(const compose::OutOfMemory &failed,
                                       std::span<const step::Step *const> chain,
                                       const std::shared_ptr<duckdb::DuckDBPyConnection> &con,
                                       const std::string &sql) {
    const bool users = session().user_connection() == con;
    const Room room = room_of(con, sql);
    auto [what, why] = memory_what_why(failed, chain);
    std::vector<std::string> fixes = memory_fixes(users, room.threads);
    if (auto hint = row_group_hint(room)) {
        why += hint->first;
        fixes.push_back(std::move(hint->second));
    }
    // Only the median takes approx: offered when a step learning in the
    // failed run asks for the exact one, by its own settings.
    const bool median = std::ranges::any_of(failed.learning(), [&](std::size_t index) {
        return index < chain.size() && chain.subspan(index, 1).front()->learns_exact_median();
    });
    if (!failed.applying() && failed.sorts() && median) {
        fixes.emplace_back("pass approx=True to the median, which is close but not exact");
    }
    throw core::UserError(std::move(what), std::move(why),
                          std::format("{}. DuckDB says: {}", joined(fixes), failed.duckdb()));
}

/// Read data for a step, unkeyed: the source, kept alive by the caller, and
/// its query.
struct Read {
    nb::object source;
    std::string sql;
};

/// Read data for `learn` or `apply`, with no key (spec §4.1).
/// @param data The user's data.
/// @param learning Whether the read is for learning.
/// @return The source and its query.
Read read_data(const nb::object &data, bool learning) {
    nb::object source = nb::cast(read(data, learning, false));
    const nb::object relation = nb::cast<const Source &>(source).relation();
    auto sql = utf8(relation.attr("sql_query")(), "relation's query");
    return {.source = std::move(source), .sql = std::move(sql)};
}

/// Say whether a class is `sq.Step` itself, which defines `learn` and
/// `apply`. The GIL must be held.
/// @param cls The class.
/// @return True for `sqlearn._steps.Step`.
bool is_step_itself(nb::handle cls) {
    return nb::getattr(cls, "__module__", nb::none()).equal(py_str("sqlearn._steps")) &&
           nb::getattr(cls, "__qualname__", nb::none()).equal(py_str("Step"));
}

/// Refuse the class guard's cases: a class extending one of sqlearn's own
/// steps (a base of it, not the class itself, names a C++ step in
/// `_sqlearn_native`), and a class of its MRO but `sq.Step` defining `learn`
/// or `apply`, named as the class defining it: a mixin's is refused too.
/// The MRO is walked in a loop, any length (ADR 0098).
/// @param cls The class being made.
void step_class(const nb::handle &cls) {
    guarded([&] {
        const auto name = utf8(cls.attr("__name__"), "class name");
        bool itself = true;
        for (const nb::handle base : cls.attr("__mro__")) {
            const nb::object own = base.attr("__dict__");
            if (!std::exchange(itself, false) &&
                nb::cast<bool>(own.attr("__contains__")(native_attribute))) {
                step::refuse_builtin_subclass(name, utf8(base.attr("__name__"), "class name"));
            }
        }
        for (const nb::handle base : cls.attr("__mro__")) {
            if (is_step_itself(base)) {
                continue;
            }
            std::vector<std::string> names;
            for (const nb::handle one : base.attr("__dict__")) {
                names.push_back(printable(nb::str(one)));
            }
            step::refuse_reserved(utf8(base.attr("__name__"), "class name"), names);
        }
        // Each class its own number, never reused: two classes of one name
        // are two identities, and an inspection is never recalled for a
        // class it was not made for.
        static std::atomic<std::uint64_t> classes{0};
        nb::setattr(cls, identity_attribute, nb::int_(++classes));
    });
}

/// Refuse a method of `sq.Step` asked of one of sqlearn's own steps, which
/// learns and applies in the engine; nothing for a user's step.
/// @param step The step.
/// @param method The method asked, such as `to_apply`.
void step_method(const nb::object &step, const nb::handle &method) {
    guarded([&] {
        if (const auto kind = native_kind(step)) {
            step::refuse_builtin_method(native_step(step, *kind)->name(),
                                        utf8(method, "method name"));
        }
    });
}

/// Refuse a chain holding one step object twice (#126 G1): a step keeps what
/// it learned on itself, so the second place would overwrite the first and
/// `apply` would use one value for both. Decided by object identity, here in
/// the bindings, where the chain is Python objects; before anything runs.
/// A list inside the list is no step and `as_step` refuses it. The GIL must
/// be held.
/// @param steps The steps.
/// @param learning Whether the chain is being learned (else applied).
/// @throws core::UserError Naming the step and both positions.
void refuse_repeated(const nb::list &steps, bool learning) {
    std::unordered_map<const void *, std::size_t> first;
    for (std::size_t at = 1; const nb::handle one : steps) {
        const auto [place, fresh] = first.emplace(one.ptr(), at);
        if (!fresh) {
            throw core::UserError(
                std::format("The same step object ({}) is at positions {} and {} of the chain.",
                            as_step(one, std::nullopt)->name(), place->second, at),
                "A step keeps what it learned on itself, so the later place would overwrite "
                "the earlier one's and apply would use one set of values for both.",
                learning ? "use two objects, such as copy.copy(step) for the second."
                         : "use two objects, copy.copy(step) made before learning, and learn the "
                           "chain again: a copy made now carries the first place's learned "
                           "values.");
        }
        ++at;
    }
}

/// Return the steps of a list as the compositor sees them, each made with
/// the GIL held.
/// @param steps The steps.
/// @return Each, wrapped.
std::vector<std::unique_ptr<step::Step>> wrapped_steps(const nb::list &steps) {
    std::vector<std::unique_ptr<step::Step>> out;
    out.reserve(steps.size());
    for (int at = 1; const nb::handle one : steps) {
        out.push_back(placed(at++, [&] { return as_step(one, std::nullopt); }));
    }
    return out;
}

/// A learned chain's users' steps being frozen (#126). Each user's step
/// keeps the answers learning made with its real values (`Learning::answers`):
/// the one its check compared for a static step, the one a later run applied
/// for a dynamic step. The chain is built as `apply` builds it, over those
/// answers, so a column learning made none for (a dynamic step nothing
/// after it read, a step that learns nothing) is asked here, once, and that
/// answer is the one kept. Bound stage by stage as `apply` binds, never run,
/// so no data is read; a step's failure there is learn's. Built-in steps are
/// not frozen: their C++ `to_apply` runs no user code and gives one answer to
/// one set of values. Made and dropped with the GIL held.
class Freezing {
public:
    /// Wrap the steps as `apply` wraps them. The GIL must be held.
    /// @param steps The steps, in order.
    /// @param learning What the chain learned; its answers are taken.
    Freezing(const nb::list &steps, compose::Learning &learning)
        : users_(steps.size(), false), kinds_(learning.kinds),
          answers_(std::move(learning.answers)) {
        answers_.resize(steps.size());
        for (std::size_t at = 0; const nb::handle one : steps) {
            users_.at(at) = !native_kind(one);
            ++at;
        }
        // A chain of built-in steps alone is built too, for the names of
        // the columns each creates (#128); its steps are not frozen.
        for (std::size_t at = 0; const nb::handle one : steps) {
            auto made =
                placed(static_cast<int>(at) + 1, [&] { return as_step(one, std::nullopt); });
            if (made->learns()) {
                // A step that learns reads the columns it learned on.
                std::vector<std::string> columns;
                for (const auto &column : learning.values.at(at)) {
                    columns.push_back(column.column);
                }
                made = std::make_unique<LearnedOn>(std::move(made), std::move(columns));
            }
            chain_.push_back(made.get());
            wrapped_.push_back(std::move(made));
            ++at;
        }
        // A step that learned nothing has no kind: its values are none, so
        // how they are written in changes nothing, and nothing is inspected.
        for (auto &kind : kinds_) {
            kind = kind.value_or(step::Kind::stable);
        }
    }
    Freezing(const Freezing &) = delete;
    Freezing(Freezing &&) = delete;
    Freezing &operator=(const Freezing &) = delete;
    Freezing &operator=(Freezing &&) = delete;
    ~Freezing() = default;

    /// Build the chain as `apply` does over the answers kept, asking a
    /// user's `to_apply` only for a column learning made no answer for;
    /// nothing when every step is built in. The GIL released, the
    /// connection's lock held: each user's method takes the GIL back for its
    /// call.
    /// @param con The connection.
    /// @param input The chain's input, as learn read it.
    /// @param learning What the chain learned.
    void run(duckdb::Connection &con, const compose::Input &input,
             const compose::Learning &learning) {
        if (chain_.empty()) {
            return;
        }
        compose::Created created{.learned = {}, .given = &created_};
        // Every stage bound alone, the last's too, so a step's SQL DuckDB
        // refuses is refused here, named, never first at apply; and the
        // whole statement bound once more, no data read, so a chain apply
        // could not run never learns (#126, #132).
        // The session's inspections: every kind is known here, so nothing is
        // inspected; a dynamic step first answering its real values is asked
        // its stand-ins twice first (#126).
        const auto statement =
            compose::apply_chain(con, input, chain_, learning.values, true,
                                 &session().inspections(), kinds_, &answers_, &created);
        compose::bind_whole(con, *statement);
    }

    /// Return the names of the columns each step created, once `run`.
    /// @return One list a step; empty when it was not run.
    [[nodiscard]] std::vector<compose::CreatedNames> created() {
        std::vector<compose::CreatedNames> out = std::move(created_);
        out.resize(users_.size());
        return out;
    }

    /// Return each step's frozen answers: null for a built-in step.
    /// @param learning What the chain learned.
    /// @return One a step.
    [[nodiscard]] std::vector<std::shared_ptr<const Frozen>>
    take(const compose::Learning &learning) {
        std::vector<std::shared_ptr<const Frozen>> out(users_.size());
        if (chain_.empty()) {
            return out;
        }
        for (std::size_t at = 0; at < users_.size(); ++at) {
            if (!users_.at(at)) {
                continue;
            }
            const step::Step &step = *chain_.at(at);
            Frozen made{.columns = {},
                        .applied = std::move(answers_.at(at)),
                        .kind = kinds_.at(at).value_or(step::Kind::stable),
                        .learns = step.learns(),
                        .keep = step.keep(),
                        .suffix = step.suffix()};
            if (made.learns) {
                for (const auto &column : learning.values.at(at)) {
                    made.columns.push_back(column.column);
                }
            } else {
                for (const auto &[column, applied] : made.applied) {
                    made.columns.push_back(column);
                }
            }
            out.at(at) = std::make_shared<const Frozen>(std::move(made));
        }
        return out;
    }

private:
    std::vector<bool> users_;
    std::vector<std::unique_ptr<step::Step>> wrapped_;
    std::vector<const step::Step *> chain_;
    std::vector<std::optional<step::Kind>> kinds_;
    std::vector<compose::Answers> answers_;
    std::vector<compose::CreatedNames> created_;
};

/// Return what each step holds as learned, read past its own attribute
/// hooks (`PyObject_GenericGetAttr`, so none of its code runs): the value,
/// or null for none. The GIL must be held.
/// @param steps The steps.
/// @return One state a step, in order.
std::vector<nb::object> learned_states(const nb::list &steps) {
    const nb::str name(learned_attribute);
    std::vector<nb::object> out;
    out.reserve(steps.size());
    for (const nb::handle step : steps) {
        nb::object held = nb::steal(PyObject_GenericGetAttr(step.ptr(), name.ptr()));
        if (!held.is_valid()) {
            PyErr_Clear(); // none held
        }
        out.push_back(std::move(held));
    }
    return out;
}

/// Put back what each step held as learned (`learned_states`), past its own
/// attribute hooks, while an error is handled: a failure putting one back is
/// cleared, so the error raised stays the one that failed the learn. The GIL
/// must be held.
/// @param steps The steps.
/// @param previous What each held.
void put_back(const nb::list &steps, const std::vector<nb::object> &previous) {
    const nb::str name(learned_attribute);
    for (std::size_t at = 0; const nb::handle step : steps) {
        const nb::object &held = previous.at(at++);
        if (PyObject_GenericSetAttr(step.ptr(), name.ptr(),
                                    held.is_valid() ? held.ptr() : nullptr) != 0) {
            PyErr_Clear(); // none to delete, or a step refusing it: the learn's error wins
        }
    }
}

/// Run `work`, a run of sqlearn's statements: when a Ctrl-C came while it
/// ran and it failed, raise the user's interrupt in place of its failure,
/// whatever DuckDB's error says; the user's interrupt raised by a step's
/// own code passes unchanged (#126, #130). The GIL must be held on return.
/// @param watch The run's watcher.
/// @param work The run.
/// @return What `work` returns.
template <class Work>
auto watching(const InterruptWatch &watch, const Work &work) -> decltype(work()) {
    try {
        return work();
    } catch (const core::Stop &) {
        throw;
    } catch (const nb::python_error &error) {
        // The user's interrupt already raised keeps its traceback.
        if (watch.tripped() && !error.matches(PyExc_KeyboardInterrupt)) {
            watch.raise();
        }
        throw;
    } catch (...) {
        if (watch.tripped()) {
            watch.raise();
        }
        throw;
    }
}

/// Learn a chain of steps from data, in as few runs as the planner allows,
/// and keep what each learned on it.
/// @param steps The steps, in order.
/// @param data The data, any input `read` reads.
/// @return What the chain learned.
compose::Learning learn_steps(const nb::list &steps, const nb::object &data) {
    refuse_repeated(steps, true);
    const RunLock run;
    const auto wrapped = refusing_reentry([&] { return wrapped_steps(steps); });
    std::vector<const step::Step *> chain;
    chain.reserve(wrapped.size());
    for (const auto &one : wrapped) {
        chain.push_back(one.get());
    }
    const auto read = read_data(data, true);
    const auto con = session().connection();
    // A Ctrl-C while DuckDB runs is the user's interrupt, whatever DuckDB's
    // error then says (#126, #130).
    const InterruptWatch watch(*con->con.GetConnection().context);
    compose::Learning learning;
    // Dropped after the connection's lock, with the GIL held.
    std::optional<Freezing> freezing;
    watching(watch, [&] {
        try {
            const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
            auto &connection = con->con.GetConnection();
            const RunConnection marked(*con);
            // DuckDB binds, plans and runs each run's statement; the steps'
            // own methods take the GIL back for their calls.
            const nb::gil_scoped_release release;
            const auto input = compose::input(connection, read.sql);
            learning = compose::learn_chain(connection, input, chain, session().inspections());
            // Each user's step frozen on the input learn read, bound once.
            {
                const nb::gil_scoped_acquire acquire;
                freezing.emplace(steps, learning);
            }
            freezing->run(connection, input, learning);
        } catch (const compose::OutOfMemory &failed) {
            // The GIL held again and the connection's lock let go.
            refuse_out_of_memory(failed, chain, con, read.sql);
        } catch (const Reentered &reentered) {
            refuse_reentered(reentered, steps);
        }
    });
    if (watch.tripped()) {
        // A Ctrl-C after the last statement: no value is kept.
        watch.raise();
    }
    refuse_if_reentered();
    if (!freezing) {
        throw core::Error("a learn ended with no chain frozen",
                          "the run either freezes its chain or throws", core::report_line());
    }
    auto frozen = freezing->take(learning);
    auto created = freezing->created();
    // A failed learn changes no step: what each held is put back on any
    // failure while the values are kept, a step's own `__setattr__` raising
    // or running sqlearn among them.
    const auto previous = learned_states(steps);
    try {
        for (std::size_t at = 0; const nb::handle step : steps) {
            nb::setattr(
                step, learned_attribute,
                nb::cast(BoundLearned::of_step(
                    wrapped.at(at)->name(), std::move(learning.values.at(at)),
                    learning.kinds.at(at), std::move(frozen.at(at)), std::move(created.at(at)))));
            ++at;
        }
        refuse_if_reentered();
    } catch (...) {
        put_back(steps, previous);
        throw; // the original error, unchanged
    }
    return learning;
}

/// Learn a step from data, a chain of one, and keep what it learned on it.
/// @param step The step.
/// @param data The data, any input `read` reads.
void step_learn(const nb::object &step, const nb::object &data) {
    guarded([&] {
        nb::list steps;
        steps.append(step);
        (void)learn_steps(steps, data);
    });
}

/// Learn a chain of steps from data and keep what each learned on it. A
/// private seam for the tests and the validation (spec §4.4, the chain
/// runner).
/// @param steps The steps, in order.
/// @param data The data, any input `read` reads.
/// @return `{"runs": count, "passes": [(run, position, step, stage, reason),
///     ...]}`.
nb::dict chain_learn(const nb::list &steps, const nb::object &data) {
    return guarded([&] {
        const compose::Learning learning = learn_steps(steps, data);
        nb::list passes;
        for (const compose::Pass &pass : learning.passes) {
            passes.append(nb::make_tuple(pass.run, pass.position, py_str(pass.step),
                                         py_str(pass.stage), py_str(pass.reason)));
        }
        nb::dict out;
        out["runs"] = learning.runs.count;
        out["passes"] = passes;
        return out;
    });
}

/// What `apply` writes in: the columns a step learned on, which it reads
/// (nothing for a step that learns nothing, which resolves `cols`), and
/// their values.
struct Applying {
    std::optional<std::vector<std::string>> columns;
    step::Values values;
    /// The kind the step learned as; none for one that learns nothing.
    std::optional<step::Kind> learned_as;
    /// A user's step's answers frozen at learn; null otherwise.
    std::shared_ptr<const Frozen> frozen;
    /// Its name, when frozen.
    std::string name;
    /// The names of the columns it created at learn (#128).
    compose::CreatedNames created;
};

/// Return what `apply` writes in for a step.
/// @param step The step.
/// @param position Its position in the chain applied, from 1.
/// @return Its columns and values.
/// @throws core::StepError When the step learns and has not learned.
Applying applying(const nb::object &step, int position) {
    if (const BoundLearned *learned = learned_of(step); learned != nullptr && learned->frozen()) {
        // Frozen at learn: nothing of the Python object is read again.
        return {.columns = learned->frozen()->columns,
                .values = *learned->values(),
                .learned_as = learned->frozen()->kind,
                .frozen = learned->frozen(),
                .name = learned->step_name(),
                .created = learned->created()};
    }
    const auto probe = as_step(step, std::nullopt);
    if (!probe->learns()) {
        return {};
    }
    const BoundLearned *learned = learned_of(step);
    if (learned == nullptr) {
        refuse_not_learned(probe->name(), position);
    }
    Applying out{.columns = std::vector<std::string>(),
                 .values = *learned->values(),
                 .learned_as = learned->learned_as(),
                 .frozen = nullptr,
                 .name = {},
                 .created = learned->created()};
    for (const auto &column : out.values) {
        out.columns->push_back(column.column);
    }
    return out;
}

/// Return a step as `apply` sees it: a user's step frozen at learn rebuilt
/// from its answers alone, any other wrapped as `as_step` wraps it. Made
/// and dropped with the GIL held.
/// @param step The step.
/// @param given What `applying` gave for it; its columns and answers moved.
/// @return The step.
std::unique_ptr<step::Step> applied_step(nb::handle step, Applying &given) {
    if (given.frozen) {
        return std::make_unique<FrozenStep>(std::move(given.name), std::move(given.frozen));
    }
    return as_step(step, std::move(given.columns));
}

/// Refuse data to apply that lacks a column the step learned on.
/// @param name The step's name.
/// @param columns The columns it learned on.
/// @param schema The data's columns.
/// @throws core::StepError Naming the first column missing.
void refuse_missing(const std::string &name, const std::vector<std::string> &columns,
                    const step::Schema &schema) {
    for (const auto &column : columns) {
        // As DuckDB finds a column: whatever the case it is asked in.
        const duckdb::Identifier asked(column);
        if (std::ranges::any_of(schema,
                                [&](const step::Field &field) { return asked == field.name; })) {
            continue;
        }
        std::string known;
        for (const auto &one : columns) {
            known += (known.empty() ? "" : ", ") + one;
        }
        throw core::StepError(
            std::format("{} (step 1) learned on the column '{}', which the data to apply lacks.",
                        name, column),
            "apply writes in the values learned for each column.",
            std::format("pass data with every column the step learned on: {}.", known), name, 1);
    }
}

/// Do nothing: a finaliser's argument stays alive until it is called.
/// @param kept The value kept.
void hold(const nb::handle &kept) {
    (void)kept;
}

/// How many bound file outputs are alive, for the test that none leaks.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::size_t> live_outputs{0};

/// A file a result is written to: `sq.out.parquet(path)` and its kin, bound
/// as `Output` (the old `_output.Output`).
struct FileOutput {
    /// Make the output.
    /// @param path The file to write, UTF-8.
    /// @param format Its format.
    FileOutput(std::string path, compose::FileFormat format)
        : path(std::move(path)), format(format) {
        ++live_outputs;
    }
    FileOutput(const FileOutput &other) : path(other.path), format(other.format) { ++live_outputs; }
    FileOutput(FileOutput &&other) noexcept : path(std::move(other.path)), format(other.format) {
        ++live_outputs;
    }
    FileOutput &operator=(const FileOutput &) = delete;
    FileOutput &operator=(FileOutput &&) = delete;
    ~FileOutput() { --live_outputs; }

    /// Return whether two outputs name the same file and format.
    /// @param other The other.
    /// @return Whether they do.
    bool operator==(const FileOutput &other) const {
        return path == other.path && format == other.format;
    }

    std::string path;
    compose::FileFormat format;
};

/// The forms `apply` hands a result back in (spec §4.5, ADR 0023, ADR 0100).
enum class Kind : std::uint8_t {
    relation, ///< DuckDB's lazy relation.
    pandas,   ///< A pandas DataFrame.
    polars,   ///< A Polars DataFrame.
    numpy,    ///< A dict of column name to numpy array.
    arrow,    ///< A pyarrow Table.
    file,     ///< A file DuckDB writes; its path.
};

/// The form `out=` names, read once before a run.
struct Destination {
    Kind kind = Kind::relation;
    std::optional<FileOutput> file; ///< For `Kind::file`.
};

/// A name `out=` takes, the kind it names and the modules it needs, in
/// the order DuckDB's conversion imports them.
struct Named {
    std::string_view name;
    Kind kind;
    std::vector<std::string_view> modules;
};

/// Return the names `out=` takes, in the order the refusal lists them.
/// @return Them.
const std::array<Named, 4> &named_kinds() {
    // Polars' frame is made by DuckDB from a pyarrow Table.
    static const std::array<Named, 4> kinds{{
        {.name = "pandas", .kind = Kind::pandas, .modules = {"pandas"}},
        {.name = "polars", .kind = Kind::polars, .modules = {"polars", "pyarrow"}},
        {.name = "numpy", .kind = Kind::numpy, .modules = {"numpy"}},
        {.name = "arrow", .kind = Kind::arrow, .modules = {"pyarrow"}},
    }};
    return kinds;
}

/// Refuse an output kind not listed.
/// @param out What `out=` was, or the session's default.
/// @throws core::UserError Naming it and the kinds listed.
[[noreturn]] void refuse_kind(const nb::handle &out) {
    std::string names;
    for (const auto &named : named_kinds()) {
        names += std::format("'{}', ", named.name);
    }
    throw core::UserError(
        std::format("out={} is not an output kind.", repr_text(out)),
        "out= names the form a result is handed back in.",
        std::format("Pass one of {}an output such as sq.out.parquet(path), or None for a lazy "
                    "relation.",
                    names));
}

/// Refuse an output kind whose library is not installed (the old `_library`):
/// each module it needs is imported, so a missing one is found before a run.
/// The GIL must be held.
/// @param named The kind.
/// @throws core::UserError Naming the module and how to install it.
void need_modules(const Named &named) {
    for (const auto module : named.modules) {
        try {
            (void)nb::module_::import_(std::string(module).c_str());
        } catch (nb::python_error &error) {
            if (!error.matches(PyExc_ModuleNotFoundError)) {
                throw;
            }
            throw core::UserError(
                std::format("out='{}' needs {}, which is not installed.", named.name, module),
                std::format("DuckDB hands a result over as {} through {} itself.", named.name,
                            module),
                std::format("install it (uv add {}), or choose another output.", module));
        }
    }
}

/// Read what `out=` names: given, or else the session's default; refused
/// before anything runs when it is no kind, or its library is missing.
/// The GIL must be held.
/// @param given What `out=` was.
/// @return The form to hand over.
/// @throws core::UserError When it is no kind, or names a missing library.
Destination destination(const nb::object &given) {
    const nb::object out = given.is_none() ? session().out() : given;
    if (out.is_none()) {
        return {};
    }
    if (nb::isinstance<FileOutput>(out)) {
        return {.kind = Kind::file, .file = nb::cast<const FileOutput &>(out)};
    }
    if (nb::isinstance<nb::str>(out)) {
        const std::string name = printable(out);
        for (const auto &named : named_kinds()) {
            if (name == named.name) {
                need_modules(named);
                return {.kind = named.kind, .file = std::nullopt};
            }
        }
    }
    refuse_kind(out);
}

/// Hand a lazy relation over in the form asked for, by DuckDB's own
/// conversions (the old `to_output`); a file is written before.
/// @param relation The relation.
/// @param to The form.
/// @return The relation, or what it converts to.
nb::object hand_over(const nb::object &relation, const Destination &to) {
    switch (to.kind) {
    case Kind::pandas:
        return relation.attr("df")();
    case Kind::polars:
        return relation.attr("pl")();
    case Kind::numpy:
        return relation.attr("fetchnumpy")();
    case Kind::arrow:
        return relation.attr("to_arrow_table")();
    case Kind::relation:
    case Kind::file:
        break;
    }
    return relation;
}

/// Return whether DuckDB's Python error, raised while a frame or array is
/// handed over, starts a diagnosis: one of DuckDB's errors, but neither an
/// interrupt nor running out of memory (explained apart, `refuse_out_of_memory`).
/// Read by its type, never its text. The GIL must be held.
/// @param error The error.
/// @return Whether a step is looked for.
bool diagnosable(const nb::python_error &error) {
    const nb::module_ duckdb_module = nb::module_::import_("duckdb");
    return error.matches(duckdb_module.attr("Error")) &&
           !error.matches(duckdb_module.attr("InterruptException")) &&
           !error.matches(duckdb_module.attr("OutOfMemoryException"));
}

/// Refuse DuckDB's Python error raised while a frame or array is handed
/// over, when it is running out of memory: as a file's (`applying`), read by
/// its type, never its text; anything else returns. The GIL must be held.
/// @param error The error.
/// @param chain The chain applied.
/// @param con The connection it ran on.
/// @param sql The input's query.
/// @throws core::UserError When DuckDB ran out of memory.
void refuse_handed_over_out_of_memory(const nb::python_error &error,
                                      std::span<const step::Step *const> chain,
                                      const std::shared_ptr<duckdb::DuckDBPyConnection> &con,
                                      const std::string &sql) {
    if (error.matches(nb::module_::import_("duckdb").attr("OutOfMemoryException"))) {
        refuse_out_of_memory(compose::OutOfMemory({}, false, true, first_line_of(error)), chain,
                             con, sql);
    }
}

/// Read what a step learned for `apply` (`applying`), a call to sqlearn its
/// own code made meanwhile refused, naming it (`refusing_reentry`). The GIL
/// must be held.
/// @param step The step.
/// @param position Its position, from 1.
/// @return What `applying` returns.
Applying applying_refusing_reentry(nb::handle step, int position) {
    return placed(position, [&] {
        return refusing_reentry(step, position,
                                [&] { return applying(nb::borrow<nb::object>(step), position); });
    });
}

/// Look for the step that failed while a frame or array was handed over, by
/// running the chain cut short (`compose::diagnose_apply`), as a file's
/// write is diagnosed; returns when none did. The GIL must be held.
/// @param chain The steps as the compositor sees them.
/// @param values What each learned.
/// @param kinds The kind each was learned as.
/// @param con The connection it ran on.
/// @param sql The input's query.
/// @throws core::StepError Naming the step that failed.
/// @throws Reentered When a step's method ran sqlearn meanwhile.
void diagnose_handed_over(const std::vector<const step::Step *> &chain,
                          const std::vector<step::Values> &values,
                          const std::vector<std::optional<step::Kind>> &kinds,
                          const std::shared_ptr<duckdb::DuckDBPyConnection> &con,
                          const std::string &sql) {
    const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
    auto &connection = con->con.GetConnection();
    const RunConnection marked(*con);
    const nb::gil_scoped_release release;
    const auto input = compose::input(connection, sql);
    compose::diagnose_apply(connection, input, chain, values, &session().inspections(), kinds,
                            true);
}

/// What `apply` gathered before it runs: each step as the compositor sees
/// it, what each learned, the kind each learned as, the names each created,
/// and the columns the first learned on.
struct Gathered {
    std::vector<const step::Step *> chain;
    std::vector<step::Values> values;
    std::vector<std::optional<step::Kind>> kinds;
    std::vector<compose::CreatedNames> created;
    std::optional<std::vector<std::string>> first;
};

/// Run `work` on a thread of a stack of `size` bytes, really that size on
/// every place (`memory::deepest_on_a_stack`), and return what it returned
/// and the deepest its stack went: a private seam for the tests of #132. The
/// GIL is let go while the thread runs and taken by it for `work`; what
/// `work` raised is raised here.
/// @param size The stack's size, in bytes.
/// @param work A callable of no argument.
/// @return `(result, bytes)`, bytes None where the place does not say.
nb::tuple on_a_stack_for_test(std::size_t size, const nb::object &work) {
    nb::object result = nb::none();
    nb::object raised;
    std::optional<std::size_t> reached;
    {
        const nb::gil_scoped_release release;
        reached = memory::deepest_on_a_stack(size, [&] {
            const nb::gil_scoped_acquire acquire;
            try {
                result = work();
            } catch (nb::python_error &error) {
                raised = nb::borrow<nb::object>(error.value());
            }
        });
    }
    if (raised.is_valid()) {
        PyErr_SetObject(raised.type().ptr(), raised.ptr());
        throw nb::python_error();
    }
    return nb::make_tuple(result, reached ? nb::object(nb::int_(*reached)) : nb::none());
}

/// Warn when a lazy relation is deeper than a thread of a 1 MiB stack can
/// bind and plan when it is read (a program's main thread on Windows):
/// DuckDB binds it again on whichever thread reads it, by recursion, where
/// sqlearn checks nothing (#132; ADR 0046, 0103). The GIL must be held.
/// @param depth The apply statement's depth (`compose::depth_of`).
void warn_if_deep(std::size_t depth) {
    if (depth <= compose::small_stack_levels) {
        return;
    }
    warn(core::WarningKind::general,
         std::format("the relation apply hands back is {} levels deep: a thread of a 1 MiB stack "
                     "(a program's main thread on Windows) that reads it may overflow its stack "
                     "in DuckDB's binder and end the process, past about {} levels. Fix: read it "
                     "on the thread that made it, or pass out= a file or a frame, which sqlearn "
                     "runs itself and checks, or split the chain.",
                     depth, compose::small_stack_levels));
}

/// Run what `apply_steps` gathered: the apply query checked and printed, a
/// file written, or a frame handed over, each refused naming the step.
/// @param to Where it goes.
/// @param gathered The chain and what it learned.
/// @param read The data.
/// @param con The session's connection.
/// @return The relation, its conversion, or the path written.
nb::object run_applied(const Destination &to, const Gathered &gathered, const Read &read,
                       const std::shared_ptr<duckdb::DuckDBPyConnection> &con) {
    std::string text;
    std::size_t deep = 0;
    try {
        const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
        auto &connection = con->con.GetConnection();
        const RunConnection marked(*con);
        // DuckDB binds the apply query and prints it; the steps' own methods
        // take the GIL back for their calls.
        const nb::gil_scoped_release release;
        const auto input = compose::input(connection, read.sql);
        if (gathered.first && !gathered.chain.empty()) {
            refuse_missing(gathered.chain.front()->name(), *gathered.first, input.schema);
        }
        compose::Inspections &memory = session().inspections();
        // Each step's created outputs keep the names they took at learn, and
        // data holding a column of one of them is refused (#128).
        compose::Created clashes{.learned = gathered.created, .given = nullptr};
        const auto statement =
            compose::apply_chain(connection, input, gathered.chain, gathered.values, false, &memory,
                                 gathered.kinds, nullptr, &clashes);
        deep = compose::depth_of(*statement);
        // A relation's query checked and printed; a file's written from the
        // tree, bound once, by its COPY. Either refused, each step's stage
        // is bound alone, the last's too, to name the step refused (ADR
        // 0075), so a step's error reads the same whatever the output; a
        // file's write also runs the chain, so a failure while it runs is
        // diagnosed by running the chain cut short, while a relation stays
        // lazy. A file whose steps all bind and run failed as a file.
        try {
            if (to.file) {
                compose::write(connection, *statement, to.file->path, to.file->format);
            } else {
                text = compose::apply_sql(*statement, connection);
            }
        } catch (const compose::Refused &) {
            compose::diagnose_apply(connection, input, gathered.chain, gathered.values, &memory,
                                    gathered.kinds, to.file.has_value());
            throw;
        }
    } catch (const compose::OutOfMemory &failed) {
        refuse_out_of_memory(failed, gathered.chain, con, read.sql);
    }
    refuse_if_reentered();
    if (to.file) {
        return nb::object(py_str(to.file->path));
    }
    nb::object relation = nb::cast(con).attr("sql")(py_str(text));
    // The relation reads what the source registered: the source lives as
    // long as the relation does (the old `_hold`).
    (void)nb::module_::import_("weakref").attr("finalize")(relation, nb::cpp_function(&hold),
                                                           read.source);
    if (to.kind == Kind::relation) {
        warn_if_deep(deep);
        return relation;
    }
    // A frame or array handed over runs the chain here, in DuckDB's
    // conversion: a failure of DuckDB's while it runs is diagnosed as a
    // file's is.
    // A Ctrl-C just before the hand-over: DuckDB would forget it when its
    // statement begins.
    if (compose::interrupt_requested()) {
        throw duckdb::InterruptException();
    }
    try {
        return hand_over(relation, to);
    } catch (const nb::python_error &error) {
        refuse_handed_over_out_of_memory(error, gathered.chain, con, read.sql);
        if (!diagnosable(error)) {
            throw;
        }
        diagnose_handed_over(gathered.chain, gathered.values, gathered.kinds, con, read.sql);
        throw;
    }
}

/// Apply a chain of steps to data, handed back in the form `out=` names: the
/// lazy relation of the apply query, every step's learned values written in,
/// DuckDB's conversion of it, or the path of the file DuckDB wrote it to.
/// @param steps The steps, in order.
/// @param data The data, any input `read` reads.
/// @param out The form to hand over: None for the session's default, a
///     kind's name, or a `FileOutput`.
/// @return The relation, its conversion, or the path written.
nb::object apply_steps(const nb::list &steps, const nb::object &data, const nb::object &out) {
    const Destination to = destination(out);
    refuse_repeated(steps, false);
    const RunLock run;
    std::vector<std::unique_ptr<step::Step>> wrapped;
    std::vector<step::Values> values;
    std::vector<std::optional<step::Kind>> kinds;
    std::vector<compose::CreatedNames> created;
    std::optional<std::vector<std::string>> first;
    wrapped.reserve(steps.size());
    values.reserve(steps.size());
    kinds.reserve(steps.size());
    for (const nb::handle one : steps) {
        Applying given = applying_refusing_reentry(one, static_cast<int>(wrapped.size()) + 1);
        kinds.push_back(given.learned_as);
        created.push_back(std::move(given.created));
        if (wrapped.empty()) {
            first = given.columns;
        }
        wrapped.push_back(
            placed(static_cast<int>(wrapped.size()) + 1, [&] { return applied_step(one, given); }));
        values.push_back(std::move(given.values));
    }
    Gathered gathered{.chain = {},
                      .values = std::move(values),
                      .kinds = std::move(kinds),
                      .created = std::move(created),
                      .first = std::move(first)};
    gathered.chain.reserve(wrapped.size());
    for (const auto &one : wrapped) {
        gathered.chain.push_back(one.get());
    }
    const auto read = read_data(data, false);
    const auto con = session().connection();
    // A Ctrl-C while DuckDB binds, writes or hands over is the user's
    // interrupt, whatever DuckDB's error then says (#126, #130).
    const InterruptWatch watch(*con->con.GetConnection().context);
    nb::object result = watching(watch, [&] { return run_applied(to, gathered, read, con); });
    if (watch.tripped()) {
        // A Ctrl-C after the last statement: the user's interrupt all the
        // same.
        watch.raise();
    }
    return result;
}

/// Apply a chain of steps (`apply_steps`), a step's method that ran sqlearn
/// refused naming it (`refuse_reentered`).
/// @param steps The steps, in order.
/// @param data The data, any input `read` reads.
/// @param out The form to hand over, as `apply_steps` takes it.
/// @return What `apply_steps` returns.
nb::object applied(const nb::list &steps, const nb::object &data, const nb::object &out) {
    try {
        return apply_steps(steps, data, out);
    } catch (const Reentered &reentered) {
        refuse_reentered(reentered, steps);
    }
}

/// Apply a step to data, a chain of one, handed back in the form `out=`
/// names.
/// @param step The step.
/// @param data The data, any input `read` reads.
/// @param out The form to hand over: None for the session's default, a
///     kind's name, or a `FileOutput`.
/// @return The relation, its conversion, or the path written.
nb::object step_apply(const nb::object &step, const nb::object &data, const nb::object &out) {
    return guarded([&] {
        nb::list steps;
        steps.append(step);
        return applied(steps, data, out);
    });
}

/// Apply a chain of steps to data, each learned, handed back as `out=` names.
/// A private seam for the tests and the validation (spec §4.4, the chain
/// runner).
/// @param steps The steps, in order.
/// @param data The data, any input `read` reads.
/// @param out The form to hand over, as `step_apply` takes it.
/// @return The relation, its conversion, or the path written.
nb::object chain_apply(const nb::list &steps, const nb::object &data, const nb::object &out) {
    return guarded([&] { return applied(steps, data, out); });
}

/// Return the text of a path: a str as it is, a path-like by `os.fspath`.
/// @param path The path.
/// @return Its UTF-8 text.
/// @throws nb::type_error When it is neither, or a path-like of bytes.
std::string path_text(const nb::handle &path) {
    nb::object text = nb::borrow(path);
    if (!nb::isinstance<nb::str>(path)) {
        if (!nb::hasattr(path, "__fspath__")) {
            const auto message = std::format("a path must be a str or a path-like, not {}",
                                             nb::cast<std::string>(nb::type_name(path.type())));
            throw nb::type_error(message.c_str());
        }
        text = nb::module_::import_("os").attr("fspath")(path);
    }
    return utf8(text, "path");
}

/// Return a file output, for `sq.out.parquet` and its kin.
/// @param path The file to write: a str or a path-like.
/// @param format DuckDB's name for its format: parquet, csv or json.
/// @return The output.
/// @throws nb::value_error For another format (a bug of `sqlearn.out`).
FileOutput out_file(const nb::handle &path, const std::string &format) {
    return guarded([&] {
        for (const auto one :
             {compose::FileFormat::parquet, compose::FileFormat::csv, compose::FileFormat::json}) {
            if (format == compose::format_name(one)) {
                return FileOutput(path_text(path), one);
            }
        }
        const auto message = std::format("cannot write '{}' files; the formats are parquet, "
                                         "csv and json",
                                         format);
        throw nb::value_error(message.c_str());
    });
}

/// Return a step's kind over data: its declaration, else the session's
/// remembered inspection, else an inspection (`compose::kind_of`); a step
/// declaring both kinds refused first. A test hook.
/// @param step The step.
/// @param data The data reaching it, any input `read` reads.
/// @return "static" or "dynamic".
std::string step_kind(const nb::object &step, const nb::object &data) {
    return guarded([&] {
        const RunLock run;
        const auto wrapped = placed(1, [&] {
            return refusing_reentry(step, 1, [&] { return as_step(step, std::nullopt); });
        });
        const auto read = read_data(data, false);
        const auto con = session().connection();
        step::Kind kind = step::Kind::stable;
        try {
            const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
            auto &connection = con->con.GetConnection();
            const RunConnection marked(*con);
            const nb::gil_scoped_release release;
            const auto input = compose::input(connection, read.sql);
            if (wrapped->declares_both_kinds()) {
                step::refuse_both_kinds(wrapped->name(), 1);
            }
            try {
                kind = compose::kind_of(*wrapped, input.schema, session().inspections(),
                                        *connection.context);
            } catch (const step::NeedsLearned &needs) {
                step::refuse_declared_static(wrapped->name(), 1, needs);
            } catch (const step::Nondeterministic &) {
                step::refuse_nondeterministic(wrapped->name(), 1);
            }
        } catch (const Reentered &reentered) {
            nb::list steps;
            steps.append(step);
            refuse_reentered(reentered, steps);
        }
        refuse_if_reentered();
        return std::string(kind == step::Kind::stable ? "static" : "dynamic");
    });
}

/// Return what a step declares, as the engine reads it. A test hook.
/// @param step The step.
/// @return `(kind, creates, keeps_inputs, copies_inputs)`: the kind
///     "static", "dynamic" or None, the created type's name or None.
nb::tuple step_declarations(const nb::object &step) {
    return guarded([&] {
        const auto wrapped = as_step(step, std::nullopt);
        nb::object kind = nb::none();
        if (const auto declared = wrapped->declared()) {
            kind = py_str(*declared == step::Kind::stable ? "static" : "dynamic");
        }
        nb::object creates = nb::none();
        if (const auto type = wrapped->creates()) {
            creates = py_str(type->ToString());
        }
        return nb::make_tuple(kind, creates, nb::bool_(wrapped->keeps_inputs()),
                              nb::bool_(wrapped->copies_inputs()));
    });
}

/// Return a step's default name: the engine's own step's name for a class
/// naming one, else "step" (`sq.Step.default_name`).
/// @param step The step.
/// @return The name.
std::string step_name(const nb::object &step) {
    return guarded([&]() -> std::string {
        if (const auto kind = native_kind(step)) {
            // Only the imputer's name follows its settings (its fill value):
            // the others' is the same for every step of their kind.
            if (*kind == "scale.standard") {
                return std::string(steps::Scale::own_name);
            }
            if (*kind == "encode.onehot") {
                return std::string(steps::OneHot::own_name);
            }
            return native_step(step, *kind)->name();
        }
        return "step";
    });
}

/// Return a step's learned values; empty for a step that learns nothing.
/// @param step The step.
/// @return Them.
nb::object step_learned(const nb::object &step) {
    return guarded([&]() -> nb::object {
        if (const BoundLearned *learned = learned_of(step)) {
            return nb::cast(*learned);
        }
        const auto probe = as_step(step, std::nullopt);
        if (probe->learns()) {
            refuse_not_learned(probe->name(), std::nullopt);
        }
        return nb::cast(BoundLearned::of_step(probe->name(), {}));
    });
}

/// Return a setting as a step prints it: its name and its value's repr,
/// read from the instance's attributes; nothing when it has its default,
/// or for `*args` and `**kwargs`. The GIL must be held.
/// @param held The step's `__dict__`.
/// @param one The `__init__` parameter.
/// @param parameter `inspect.Parameter`.
/// @return The name and the repr, or nothing.
std::optional<std::pair<std::string, std::string>> setting(const nb::object &held, nb::handle one,
                                                           const nb::object &parameter) {
    const nb::object kind = one.attr("kind");
    if (kind.is(parameter.attr("VAR_POSITIONAL")) || kind.is(parameter.attr("VAR_KEYWORD"))) {
        return std::nullopt;
    }
    const nb::object name = one.attr("name");
    const nb::object fallback = one.attr("default");
    const nb::object value = held.attr("get")(name, fallback);
    if (value.is(parameter.attr("empty")) || value.is(fallback)) {
        return std::nullopt;
    }
    bool equal = false;
    try {
        equal = value.equal(fallback);
    } catch (nb::python_error &) {
        equal = false; // a value that cannot be compared is shown
    }
    if (equal) {
        return std::nullopt;
    }
    return std::make_pair(printable(name), repr_text(value));
}

/// Return the call that builds a step, for its `repr`: the engine's own
/// step's choice, else its kind (`sq.scale.standard`) or a user's class
/// called with its settings by keyword. The engine's own step is built only
/// when a setting differs from its default: with none, its kind called with
/// nothing is the call. A setting changed after the step was made to one
/// refused prints by keyword too: a `repr` never raises, and `learn`
/// refuses it. The GIL must be held.
/// @param step The step.
/// @param settings The settings differing from their defaults.
/// @return The call.
std::string call_of(const nb::object &step,
                    const std::vector<std::pair<std::string, std::string>> &settings) {
    const auto kind = native_kind(step);
    if (!kind) {
        return group::call_repr(type_kind(step), {}, settings);
    }
    // Only the imputer prints a call of its own (`Step::call`): building the
    // others' C++ step would give the same call and may refuse a setting.
    if (settings.empty() || *kind != "impute") {
        return group::call_repr("sq." + *kind, {}, settings);
    }
    std::unique_ptr<step::Step> native;
    try {
        native = native_step(step, *kind);
    } catch (const core::UserError &) {
        return group::call_repr("sq." + *kind, {}, settings);
    }
    if (auto called = native->call(settings)) {
        return *std::move(called);
    }
    return group::call_repr("sq." + *kind, {}, settings);
}

/// Return the settings a step prints: those that differ from their
/// defaults, read from its `__init__`'s parameters. The GIL must be held.
/// @param step The step.
/// @return Each setting's name and `repr`, in the parameters' order.
std::vector<std::pair<std::string, std::string>> shown_settings(const nb::object &step) {
    const nb::module_ inspect = nb::module_::import_("inspect");
    const nb::object held = nb::getattr(step, "__dict__", nb::dict());
    const nb::object parameters =
        inspect.attr("signature")(step.type().attr("__init__")).attr("parameters");
    std::vector<std::pair<std::string, std::string>> settings;
    bool first = true;
    for (const nb::handle one : parameters.attr("values")()) {
        if (!first) {
            if (auto shown = setting(held, one, inspect.attr("Parameter"))) {
                settings.push_back(*std::move(shown));
            }
        }
        first = false; // self
    }
    return settings;
}

std::string call_text(const nb::object &step) {
    try {
        return call_of(step, shown_settings(step));
    } catch (const nb::python_error &) {
        // A setting whose `repr` raises: the report names the class alone,
        // and the error it is part of is raised as it is.
        return type_kind(step);
    }
}

/// Print a step: its class and the settings that differ from their
/// defaults, read from its `__init__`'s parameters, then, once it has
/// learned something, the table of what it learned.
/// @param step The step.
/// @return The text.
std::string step_repr(const nb::object &step) {
    return guarded([&] {
        // The engine's own step prints as the call that builds it,
        // `sq.scale.standard(...)`; a user's as its class.
        auto text = call_of(step, shown_settings(step));
        const BoundLearned *learned = learned_of(step);
        if (learned != nullptr && !learned->names().empty()) {
            text += "\n" + learned->repr();
        }
        return text;
    });
}

constexpr const char *learned_doc = R"(What a step learned, read by name.

``learned.<name>`` gives that value for every column, as a dict keyed by
column; ``learned["<column>"]`` gives one column's values, whose
``.<name>`` is a Python value (a float, an int, a str, a list, a zoned
timestamp in UTC). Inside a step's ``to_apply``, ``learned.<name>`` is an
expression instead (a list stays a list), so the step builds SQL with it.
It has no public method, so no learned name is hidden; printed, it is a
table with one row a column. On a step that learns nothing it is empty.

Examples
--------
>>> import numpy as np
>>> import sqlearn as sq
>>> step = sq.Step(to_learn=lambda x: {"top": sq.agg.max(x)})
>>> learned = step.learn({"a": np.array([3])}).learned
>>> learned.top
{'a': 3}
>>> learned["a"].top
3
)";

constexpr const char *output_doc =
    R"(Where a result goes when it is not handed back in memory: a file.

Build one with `sq.out.parquet`, `sq.out.csv` or `sq.out.json`. DuckDB writes
the file itself (``COPY ... TO``), streaming, never through Python's memory.

Attributes
----------
path : str
    The file to write.
format : str
    DuckDB's name for the file format: ``parquet``, ``csv`` or ``json``.

Examples
--------
>>> import sqlearn as sq
>>> sq.out.parquet("prepared.parquet")
Output(path='prepared.parquet', format='parquet')
)";

/// Add `Output` and `out_file` to the module.
/// @param m The _native module.
void add_out(nb::module_ &m) {
    m.def("out_file", &out_file, nb::arg("path"), nb::arg("format"),
          nb::sig("def out_file(path: object, format: str) -> Output"),
          "Return the output writing a result to a file of a format DuckDB writes.");
    // A module loaded again (sqlearn._native.load) finds the type bound.
    if (nb::type<FileOutput>().is_valid()) {
        m.attr("Output") = nb::type<FileOutput>();
        return;
    }
    using Self = const FileOutput &;
    nb::class_<FileOutput>(m, "Output", output_doc)
        .def_prop_ro(
            "path", [](Self self) { return py_str(self.path); }, "The file to write.")
        .def_prop_ro(
            "format", [](Self self) { return py_str(compose::format_name(self.format)); },
            "DuckDB's name for the file format: parquet, csv or json.")
        .def(
            "__eq__",
            [](Self self, const nb::handle &other) -> nb::object {
                if (!nb::isinstance<FileOutput>(other)) {
                    return nb::borrow(Py_NotImplemented);
                }
                return nb::bool_(self == nb::cast<const FileOutput &>(other));
            },
            nb::arg("other").none(), nb::sig("def __eq__(self, other: object, /) -> bool"))
        .def(
            "__hash__",
            [](Self self) {
                return nb::hash(
                    nb::make_tuple(py_str(self.path), py_str(compose::format_name(self.format))));
            },
            nb::sig("def __hash__(self) -> int"))
        .def("__repr__", [](Self self) {
            return guarded([&] {
                return std::format("Output(path={}, format='{}')", repr_text(py_str(self.path)),
                                   compose::format_name(self.format));
            });
        });
}

} // namespace

void add_steps(nb::module_ &m) {
    add_out(m);
    m.def("step_class", &step_class, nb::arg("cls"), nb::sig("def step_class(cls: type) -> None"),
          "Refuse a step's class that extends a step of sqlearn's own, or defines learn or\n"
          "apply, sqlearn's own actions.");
    m.def("step_method", &step_method, nb::arg("step"), nb::arg("method"),
          nb::sig("def step_method(step: object, method: str) -> None"),
          "Refuse a method of sq.Step asked of a step of sqlearn's own, which learns and\n"
          "applies in the engine.");
    m.def("step_learn", &step_learn, nb::arg("step"), nb::arg("data"),
          nb::sig("def step_learn(step: object, data: object) -> None"),
          "Learn a step from data, a chain of one, and keep what it learned on it.");
    m.def("step_apply", &step_apply, nb::arg("step"), nb::arg("data"), nb::arg("out").none(),
          nb::sig("def step_apply(step: object, data: object, out: object) -> object"),
          "Apply a step to data, its learned values written in, handed back as out=\n"
          "names: the lazy relation, DuckDB's conversion of it, or the path of the\n"
          "file DuckDB wrote.");
    m.def("chain_learn", &chain_learn, nb::arg("steps"), nb::arg("data"),
          nb::sig("def chain_learn(steps: list[object], data: object) -> dict[str, object]"),
          "Learn a chain of steps from data in runs, keep what each learned on it, and\n"
          "return {\"runs\": count, \"passes\": [(run, position, step, stage, reason), ...]}.");
    m.def("chain_apply", &chain_apply, nb::arg("steps"), nb::arg("data"),
          nb::arg("out").none() = nb::none(),
          nb::sig("def chain_apply(steps: list[object], data: object, out: object = None) -> "
                  "object"),
          "Apply a chain of learned steps to data, handed back as out= names, as\n"
          "step_apply does.");
    m.def("step_learned", &step_learned, nb::arg("step"),
          nb::sig("def step_learned(step: object) -> Learned"),
          "Return what a step learned; empty for a step that learns nothing.");
    m.def("step_name", &step_name, nb::arg("step"), nb::sig("def step_name(step: object) -> str"),
          "Return a step's default name: the engine's own step's for a built-in step, else\n"
          "\"step\".");
    add_settings(m);
    m.def("step_repr", &step_repr, nb::arg("step"), nb::sig("def step_repr(step: object) -> str"),
          "Return a step's settings, and the table of what it learned once it has.");
    m.def(
        "_request_interrupt_for_test", [] { compose::request_interrupt(); },
        nb::sig("def _request_interrupt_for_test() -> None"),
        "Ask the run in progress to stop before its next statement, as a SIGINT does.");
    m.def(
        "_leave_sigint_watcher_installed_for_test",
        [] { guarded([] { leave_watcher_installed_for_test(); }); },
        nb::sig("def _leave_sigint_watcher_installed_for_test() -> None"),
        "Leave the SIGINT watcher's handler in place with no run watched.");
    m.def(
        "_stack_left", [] { return memory::stack_left(); },
        nb::sig("def _stack_left() -> int | None"),
        "Return the stack left to the calling thread, in bytes.");
    m.def(
        "_on_a_stack_for_test",
        [](std::size_t size, const nb::object &work) {
            return guarded([&] { return on_a_stack_for_test(size, work); });
        },
        nb::arg("size"), nb::arg("work"),
        nb::sig("def _on_a_stack_for_test(size: int, work: object) -> tuple[object, int | None]"),
        "Run work on a thread of a stack of size bytes; return its result and the deepest "
        "the stack went.");
    m.def(
        "_small_stack_levels", [] { return compose::small_stack_levels; },
        nb::sig("def _small_stack_levels() -> int"),
        "Return the depth past which a lazy relation warns of a 1 MiB reader.");
    m.def(
        "_stack_used", [] { return memory::stack_used(); },
        nb::sig("def _stack_used() -> int | None"),
        "Return the stack the calling thread has committed so far (Windows), in bytes.");
    m.def("_step_kind", &step_kind, nb::arg("step"), nb::arg("data"),
          "Return a step's kind over data, \"static\" or \"dynamic\": declared, remembered\n"
          "or inspected.");
    m.def("_step_declarations", &step_declarations, nb::arg("step"),
          "Return what a step declares: (kind, creates, keeps_inputs, copies_inputs).");
    m.def(
        "_check_built_ins", [](bool on) { guarded([&] { compose::check_built_ins(on); }); },
        nb::arg("on"), nb::sig("def _check_built_ins(on: bool) -> None"),
        "Check built-in steps' declarations against the columns they make, raising a\n"
        "wrong one as sqlearn's bug: for sqlearn's own tests (off in a release build).");
    m.def(
        "_live_learned", [] { return guarded([] { return live_learned.load(); }); },
        "Return how many bound learned values are alive, for the test that none leaks.");
    m.def(
        "_live_outputs", [] { return guarded([] { return live_outputs.load(); }); },
        "Return how many bound file outputs are alive, for the test that none leaks.");
    // A module loaded again (sqlearn._native.load) finds the type bound.
    if (nb::type<BoundLearned>().is_valid()) {
        m.attr("Learned") = nb::type<BoundLearned>();
        return;
    }
    using Self = const BoundLearned &;
    nb::class_<BoundLearned>(m, "Learned", learned_doc)
        .def(
            "__getattr__",
            [](Self self, const nb::handle &name) {
                return guarded([&] { return self.get(utf8(name, "learned name")); });
            },
            nb::arg("name"), nb::sig("def __getattr__(self, name: str, /) -> object"))
        .def(
            "__getitem__",
            [](Self self, const nb::handle &column) {
                return guarded([&] { return self.column(utf8(column, "column name")); });
            },
            nb::arg("column"), nb::sig("def __getitem__(self, column: str, /) -> Learned"))
        .def(
            "__dir__",
            [](Self self) {
                return guarded([&] {
                    nb::list out;
                    for (const auto &name : self.names()) {
                        out.append(py_str(name));
                    }
                    return out;
                });
            },
            nb::sig("def __dir__(self) -> list[str]"))
        .def("__repr__", [](Self self) { return guarded([&] { return self.repr(); }); });
}

} // namespace sq::bindings
