/// @file
/// `sq.Step` in Python: `src/sqlearn/_steps.py` hands each call here. A
/// Python step is wrapped in `PyStep`, a `step::Step` that calls the
/// object's own `to_learn`, `to_apply` and `after_learn` with the GIL taken
/// back, so the compositor builds its SQL as for a C++ step; `Learned` gives
/// what it learned as Python values outside and as expressions inside
/// `to_apply`. Every rule is the engine's: the bindings classify what Python
/// holds and convert it.
#include "bindings/steps.hpp"

#include "agg/agg.hpp"
#include "bindings/expressions.hpp"
#include "bindings/guard.hpp"
#include "bindings/inputs.hpp"
#include "bindings/session.hpp"
#include "compose/compose.hpp"
#include "core/expects.hpp"
#include "expr/tree.hpp"
#include "group/group.hpp"
#include "select/select.hpp"
#include "step/step.hpp"
#include "steps/impute.hpp"
#include "steps/onehot.hpp"
#include "steps/scale.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/type_visitor.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/client_properties.hpp"
#include "duckdb_python/pyconnection/pyconnection.hpp"
#include "duckdb_python/python_objects.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>
// nanobind's casters for the arguments and the results, which the calls
// below use through templates, so no symbol of them is named here.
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
#include <functional>
#include <memory>
#include <mutex>
#include <optional>
#include <span>
#include <string>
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

/// Return the lines of a table, each cell left-aligned in its column, two
/// spaces between columns, no space at a line's end.
/// @param rows The rows, the header first; each as long as the header.
/// @return The table.
std::string table(const std::vector<std::vector<std::string>> &rows) {
    std::vector<std::size_t> widths;
    for (const auto &row : rows) {
        widths.resize(std::max(widths.size(), row.size()), 0);
        for (std::size_t i = 0; i < row.size(); ++i) {
            widths.at(i) = std::max(widths.at(i), row.at(i).size());
        }
    }
    std::string out;
    for (const auto &row : rows) {
        std::string line;
        for (std::size_t i = 0; i < row.size(); ++i) {
            line += row.at(i);
            if (i + 1 < row.size()) {
                line += std::string(widths.at(i) - row.at(i).size() + 2, ' ');
            }
        }
        while (!line.empty() && line.back() == ' ') {
            line.pop_back();
        }
        out += (out.empty() ? "" : "\n") + line;
    }
    return out;
}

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
    static BoundLearned of_step(std::string step, step::Values values,
                                std::optional<step::Kind> learned_as = std::nullopt) {
        BoundLearned learned(Kind::step);
        learned.step_ = std::move(step);
        learned.learned_as_ = learned_as;
        learned.values_ = std::make_shared<const step::Values>(std::move(values));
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
          learned_as_(other.learned_as_) {
        ++live_learned;
    }
    BoundLearned(BoundLearned &&other) noexcept
        : kind_(other.kind_), step_(std::move(other.step_)), values_(std::move(other.values_)),
          column_(other.column_), column_name_(std::move(other.column_name_)),
          entries_(std::move(other.entries_)), read_(std::move(other.read_)),
          learned_as_(other.learned_as_) {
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
};

/// Say whether a value is an instance of `collections.abc.Mapping`.
/// @param value The value.
/// @return True for a mapping.
bool is_mapping(nb::handle value) {
    const nb::object mapping = nb::module_::import_("collections.abc").attr("Mapping");
    const int answer = PyObject_IsInstance(value.ptr(), mapping.ptr());
    if (answer < 0) {
        throw nb::python_error();
    }
    return answer == 1;
}

/// Return the pairs a mapping's items or a sequence of pairs give; an
/// element that is no pair gives (None, None), for the caller to refuse.
/// The GIL must be held.
/// @param given A mapping, or a list or tuple of pairs.
/// @return The pairs, in order.
std::vector<std::pair<nb::object, nb::object>> pairs_of(const nb::object &given) {
    const nb::object items = is_mapping(given) ? given.attr("items")() : given;
    std::vector<std::pair<nb::object, nb::object>> out;
    for (const nb::handle item : items) {
        std::vector<nb::object> parts;
        if (nb::isinstance<nb::tuple>(item)) {
            for (const nb::handle part : item) {
                parts.push_back(nb::borrow(part));
            }
        }
        if (parts.size() == 2) {
            out.emplace_back(parts.front(), parts.back());
        } else {
            out.emplace_back(nb::none(), nb::none());
        }
    }
    return out;
}

/// Return the name of a value's type, for a message.
/// @param value The value.
/// @return `list`, `int`, ...
std::string kind_of(nb::handle value) {
    return printable(nb::getattr(value.type(), "__name__"));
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
    const nb::object method = nb::getattr(step, "default_name", nb::none());
    if (method.is_none()) {
        return "step";
    }
    const nb::object given = method();
    const auto cls = kind_of(step);
    if (!nb::isinstance<nb::str>(given)) {
        const auto kind = kind_of(given);
        constexpr std::string_view vowels = "aeiouAEIOU";
        const std::string_view article =
            !kind.empty() && vowels.contains(kind.front()) ? "an" : "a";
        throw core::StepError(
            std::format("{}.default_name returned {} {}, not a str.", cls, article, kind),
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

/// The settings every step reads from its Python object: `cols`, `keep`
/// and `suffix`.
struct Settings {
    std::optional<select::Selector> cols;
    bool keep = false;
    std::optional<std::string> suffix;
};

/// Read a step's `cols`, `keep` and `suffix`. The GIL must be held.
/// @param object The step.
/// @return Its settings: `cols` as a selector, `keep` by its truth, `suffix`
///     as UTF-8.
Settings settings_of(nb::handle object) {
    Settings out;
    const nb::object cols = nb::getattr(object, "cols", nb::none());
    if (!cols.is_none()) {
        out.cols = selector_of(cols);
    }
    out.keep = nb::cast<bool>(nb::bool_(nb::getattr(object, "keep", nb::bool_(false))));
    const nb::object suffix = nb::getattr(object, "suffix", nb::none());
    if (!suffix.is_none()) {
        out.suffix = utf8(suffix, "suffix");
    }
    return out;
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
            std::format("{}.creates is a{} {}, not a DuckDB type.", cls,
                        std::string_view("aeiouAEIOU").contains(kind_of(given).front()) ? "n" : "",
                        kind_of(given)),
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

/// Return a step's declarations, read from the object. The GIL must be
/// held. `dynamic` true declares the step dynamic; else `static` given
/// declares it static when true, dynamic when false (the old `classify`).
/// @param object The step.
/// @param cls Its class's name.
/// @param name Its name.
/// @return Them.
Declarations declarations_of(nb::handle object, const std::string &cls, const std::string &name) {
    const auto truth = [&](const char *attribute) -> std::optional<bool> {
        const nb::object given = nb::getattr(object, attribute, nb::none());
        if (given.is_none()) {
            return std::nullopt;
        }
        return nb::cast<bool>(nb::bool_(given));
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
    const nb::object creates = nb::getattr(object, "creates", nb::none());
    if (!creates.is_none()) {
        out.creates = created_type(creates, cls, name);
    }
    out.keeps_inputs = truth("keeps_inputs").value_or(false);
    out.copies_inputs = truth("copies_inputs").value_or(false);
    return out;
}

/// The attribute of a step's own class holding its number, given when the
/// class is made (`step_class`): two classes of one name are two identities.
constexpr const char *identity_attribute = "_sqlearn_identity";

/// Return whether a setting can key an identity by its repr: a function's
/// repr, and an object's default one, hold an address a later object may
/// reuse once it is collected (the old `_by_identity`). The GIL must be held.
/// @param value The setting's value.
/// @return False for such a value.
bool keyed_by_repr(nb::handle value) {
    const nb::module_ types = nb::module_::import_("types");
    for (const char *kind :
         {"FunctionType", "MethodType", "BuiltinFunctionType", "BuiltinMethodType"}) {
        if (nb::isinstance(value, types.attr(kind))) {
            return false;
        }
    }
    if (nb::isinstance(value, nb::module_::import_("functools").attr("partial"))) {
        return false;
    }
    const nb::object object_repr = nb::module_::import_("builtins").attr("object").attr("__repr__");
    return !value.type().attr("__repr__").is(object_repr);
}

/// Return a step's class as its identity names it: its module, qualified
/// name and number. The GIL must be held.
/// @param cls The class.
/// @return `<module>.<qualname>#<number>`, no number for `sq.Step` itself.
std::string class_key(nb::handle cls) {
    std::string out = printable(nb::str(cls.attr("__module__"))) + "." +
                      printable(nb::str(cls.attr("__qualname__")));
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

/// Return a Python step's identity: its class (`class_key`), and the repr
/// of each `__init__` setting as the instance holds it under the
/// parameter's name; nothing when a setting is not held so
/// (`held_setting`), cannot key it (`keyed_by_repr`), or Python cannot read
/// it. The GIL must be held.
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
            if (std::exchange(first, false) || kind.is(parameter.attr("VAR_POSITIONAL")) ||
                kind.is(parameter.attr("VAR_KEYWORD"))) {
                continue; // self, *args, **kwargs
            }
            const auto value = held_setting(held, one, own_init);
            if (!value || !keyed_by_repr(*value)) {
                return std::nullopt;
            }
            out += std::exchange(separator, ", ");
            out += printable(nb::str(one.attr("name"))) + "=" + repr_text(*value);
        }
        return out + ')';
    } catch (nb::python_error &error) {
        if (!error.matches(PyExc_Exception) || error.matches(PyExc_MemoryError)) {
            throw; // KeyboardInterrupt and its kind stop it
        }
        return std::nullopt; // never remembered: inspected each time
    }
}

/// Call a step's own Python method: a KeyboardInterrupt, a SystemExit or a
/// MemoryError it raises becomes `core::Stop`, which no catch of a step's
/// failures takes (an inspection would read it as a dynamic step), and
/// `guarded` raises it again as Python raised it. The GIL must be held.
/// @param call The call.
/// @return What it returns.
template <class Call> nb::object stoppable(const Call &call) {
    try {
        return call();
    } catch (nb::python_error &error) {
        if (!error.matches(PyExc_Exception) || error.matches(PyExc_MemoryError)) {
            throw core::Stop(std::current_exception());
        }
        throw;
    }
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
        : object_(nb::borrow(object)), class_(kind_of(object)), name_(default_name(object)),
          settings_(settings_of(object)), to_learn_(nb::getattr(object, "to_learn", nb::none())),
          to_apply_(nb::getattr(object, "to_apply", nb::none())),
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
        const nb::object given = stoppable([&] { return to_learn_(column(x)); });
        if (!is_mapping(given)) {
            throw core::StepError(
                std::format("{}.to_learn returned a{} {}, not a mapping.", class_,
                            article(kind_of(given)), kind_of(given)),
                "to_learn says what to learn from a column: each learned name and the aggregate "
                "computing it.",
                "return a dict, such as {'low': sq.agg.min(x)}.", name_, 0);
        }
        const nb::object type = expression_type();
        step::Learns learns;
        for (const auto &[key, value] : pairs_of(given)) {
            if (!nb::isinstance<nb::str>(key)) {
                throw core::StepError(std::format("{}.to_learn gave a name of type {}, not a str.",
                                                  class_, kind_of(key)),
                                      "each learned value is read by its name, as learned.<name>.",
                                      "name each learned value with a str.", name_, 0);
            }
            auto name = utf8(key, "learned name");
            if (!is_expression(value, type)) {
                throw core::StepError(
                    std::format("{}.to_learn gave '{}' as a{} {}, not an expression.", class_, name,
                                article(kind_of(value)), kind_of(value)),
                    "each learned value is an aggregate over the column, built as SQL.",
                    std::format("give an aggregate of x, such as {{'{}': sq.agg.min(x)}}.", name),
                    name_, 0);
            }
            learns.push_back({.name = std::move(name), .aggregate = from_python(value)});
        }
        return learns;
    }

    [[nodiscard]] step::Applied to_apply(const step::Field &x,
                                         const step::Learned &learned) const override {
        const nb::gil_scoped_acquire acquire;
        const nb::object xs = column(x);
        if (to_apply_.is_none()) {
            return from_python(xs);
        }
        const nb::object given =
            two_ ? applied_with(x, xs, learned) : stoppable([&] { return to_apply_(xs); });
        const nb::object type = expression_type();
        if (is_expression(given, type)) {
            return from_python(given);
        }
        if (!is_mapping(given) && !nb::isinstance<nb::list>(given) &&
            !nb::isinstance<nb::tuple>(given)) {
            throw core::StepError(
                std::format("{}.to_apply returned a{} {}, not an expression.", class_,
                            article(kind_of(given)), kind_of(given)),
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

    void after_learn(const step::Values &values) const override {
        const nb::gil_scoped_acquire acquire;
        (void)object_.attr("after_learn")(nb::cast(BoundLearned::of_step(name_, values)));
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

    [[nodiscard]] bool copies_inputs() const override { return declarations_.copies_inputs; }

    [[nodiscard]] std::optional<select::Selector> cols() const override { return settings_.cols; }

    /// Return the step's identity, read when first asked: its class and the
    /// repr of its settings (`identity_of`).
    [[nodiscard]] std::optional<std::string> identity() const override {
        const nb::gil_scoped_acquire acquire;
        if (!identity_) {
            identity_ = identity_of(object_);
        }
        return *identity_;
    }

private:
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
    /// @throws nanobind::python_error What `to_apply` raised.
    /// @throws core::Stop For the user's interrupt.
    [[nodiscard]] nb::object applied_with(const step::Field &x, const nb::object &xs,
                                          const step::Learned &learned) const {
        if (learned.as_values()) {
            return stoppable([&] { return to_apply_(xs, inside_of(x, learned, true, nullptr)); });
        }
        auto read = std::make_shared<std::string>();
        try {
            return stoppable([&] { return to_apply_(xs, inside_of(x, learned, false, read)); });
        } catch (const nb::python_error &error) {
            const auto names = learned.names();
            const bool references = !names.empty() && learned.value(names.front()) == nullptr;
            if (references && declarations_.kind == step::Kind::stable && !read->empty()) {
                throw step::NeedsLearned(*read, error.matches(PyExc_TypeError));
            }
            throw;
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

    /// Return the article before a type's name: "n" before a vowel.
    /// @param type The name.
    /// @return "n" or "".
    [[nodiscard]] static std::string_view article(std::string_view type) {
        constexpr std::string_view vowels = "aeiouAEIOU";
        return !type.empty() && vowels.contains(type.front()) ? "n" : "";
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
};

/// The attribute of a step's class naming the engine's own step it is, such
/// as `scale.standard`: `sq.<kind>` builds it.
constexpr const char *native_attribute = "_sqlearn_native";

/// Return the engine's own step a step's class names, or nothing.
/// @param object The step.
/// @return Its kind, such as `scale.standard`; nothing for a user's step.
std::optional<std::string> native_kind(nb::handle object) {
    const nb::object kind = nb::getattr(object.type(), native_attribute, nb::none());
    if (kind.is_none()) {
        return std::nullopt;
    }
    return utf8(kind, "built-in step's kind");
}

/// The setting that takes the method's own centre, spread or feature range
/// (the old `DEFAULT`).
constexpr std::string_view default_setting = "default";

/// Say whether a setting is `"default"`.
/// @param value The setting.
/// @return True for a str equal to it.
bool is_default(nb::handle value) {
    return nb::isinstance<nb::str>(value) && value.equal(py_str(default_setting));
}

/// Return a centre or spread as the step stores it, checked by the engine
/// (steps::check_part): None, `"default"`, or the aggregate, the one of
/// `sq.agg` for a name. The GIL must be held.
/// @param setting `center` or `spread`.
/// @param value The value given.
/// @return The setting.
nb::object part_setting(std::string_view setting, nb::handle value) {
    const steps::GivenPart given{
        .none = value.is_none(), .item = classify(value), .aggregate = aggregate_of(value)};
    const steps::CheckedPart checked = steps::check_part(setting, given);
    switch (checked.is) {
    case steps::CheckedPart::Is::none:
        return nb::none();
    case steps::CheckedPart::Is::method:
        return py_str(default_setting);
    case steps::CheckedPart::Is::aggregate:
        break;
    }
    if (checked.named && checked.aggregate) {
        return nb::module_::import_("sqlearn.agg").attr(py_str(checked.aggregate->name()));
    }
    return nb::borrow(value);
}

/// Return a feature range as the step stores it, checked by the engine
/// (steps::check_range): `"default"`, or a tuple of the two numbers given.
/// The GIL must be held.
/// @param value The value given.
/// @return The setting.
nb::object range_setting(nb::handle value) {
    steps::GivenRange given{.none = value.is_none(), .item = classify(value), .items = {}};
    std::vector<nb::object> items;
    if (given.item.is == agg::Given::Is::sequence) {
        for (const nb::handle item : value) {
            items.push_back(nb::borrow(item));
            given.items.push_back(classify(item));
        }
    }
    if (!steps::check_range(given)) {
        return py_str(default_setting);
    }
    return nb::make_tuple(items.front(), items.back());
}

/// A scaler's centre, spread and feature range as the step stores them.
struct ScaleSettings {
    nb::object center;
    nb::object spread;
    nb::object feature_range;
};

/// Check a scaler's centre, spread and feature range, in that order, and
/// return each as the step stores it (`part_setting`, `range_setting`). The
/// GIL must be held.
/// @param center The centre given.
/// @param spread The spread given.
/// @param feature_range The feature range given.
/// @return The three.
ScaleSettings checked_settings(nb::handle center, nb::handle spread, nb::handle feature_range) {
    ScaleSettings out;
    out.center = part_setting("center", center);
    out.spread = part_setting("spread", spread);
    out.feature_range = range_setting(feature_range);
    return out;
}

/// Check a scaler's centre, spread and feature range (`checked_settings`).
/// @param center The centre given.
/// @param spread The spread given.
/// @param feature_range The feature range given.
/// @return The three, as the step stores them.
nb::tuple scale_settings(nb::handle center, nb::handle spread, nb::handle feature_range) {
    return guarded([&] {
        const ScaleSettings checked = checked_settings(center, spread, feature_range);
        return nb::make_tuple(checked.center, checked.spread, checked.feature_range);
    });
}

/// Return a centre or spread as the engine's scaler takes it, from a
/// setting `part_setting` stored. The GIL must be held.
/// @param setting The setting: None, `"default"` or an aggregate.
/// @param own The method's own.
/// @return Nothing for None, `own` for `"default"`, the aggregate
///     otherwise, built by the user's own build for one of the user's own.
std::optional<steps::Part> part_of(nb::handle setting, std::optional<steps::Part> own) {
    if (setting.is_none()) {
        return std::nullopt;
    }
    if (is_default(setting)) {
        return own;
    }
    auto aggregate = aggregate_of(setting);
    SQ_EXPECTS(aggregate.has_value());
    steps::Part part{.aggregate = *std::move(aggregate), .build = {}};
    if (part.aggregate.kind() == agg::Kind::user) {
        // The user's own build, called with the GIL taken back (the
        // compositor runs with it released), its expression bridged as G1's.
        part.build = [called = nb::borrow(setting)](expr::Tree x) {
            const nb::gil_scoped_acquire acquire;
            return from_python(called(to_python(*x)));
        };
    }
    return part;
}

/// Return a scaler's centre, spread and feature range, read from its
/// settings, checked again (a setting changed after it was made is refused
/// as when given). The GIL must be held.
/// @param object The step.
/// @return Its parts.
steps::Parts parts_of(nb::handle object) {
    const nb::object fallback = py_str(default_setting);
    const ScaleSettings checked = checked_settings(nb::getattr(object, "center", fallback),
                                                   nb::getattr(object, "spread", fallback),
                                                   nb::getattr(object, "feature_range", fallback));
    steps::Parts standard = steps::Parts::standard();
    steps::Parts parts{.center = part_of(checked.center, std::move(standard.center)),
                       .spread = part_of(checked.spread, std::move(standard.spread)),
                       .feature_range = std::nullopt};
    if (!is_default(checked.feature_range)) {
        std::vector<double> ends;
        for (const nb::handle end : checked.feature_range) {
            ends.push_back(nb::cast<double>(nb::float_(end)));
        }
        parts.feature_range = std::pair{ends.at(0), ends.at(1)};
    }
    return parts;
}

/// Return a fill value as the engine's checks read it (steps::GivenFill):
/// None, an aggregate, an expression and the constant it holds, or any other
/// value and the constant DuckDB makes of it. The GIL must be held.
/// @param value The value given.
/// @return Its classification.
steps::GivenFill given_fill(nb::handle value) {
    steps::GivenFill given{.is = steps::GivenFill::Is::value,
                           .item = classify(value),
                           .aggregate = aggregate_of(value),
                           .constant = std::nullopt,
                           .text = {}};
    if (value.is_none()) {
        given.is = steps::GivenFill::Is::none;
    } else if (given.aggregate) {
        given.is = steps::GivenFill::Is::aggregate;
    } else if (is_expression(value, expression_type())) {
        given.is = steps::GivenFill::Is::expression;
        given.constant = constant_of(*from_python(value));
        given.text = printable(nb::str(value));
    } else {
        try {
            given.constant = constant_of(*constant_from_python(value));
        } catch (nb::python_error &e) {
            // A value DuckDB makes no constant of: the engine refuses it.
            if (!e.matches(PyExc_TypeError)) {
                throw;
            }
        }
    }
    return given;
}

/// Return a fill value as the step stores it, checked by the engine
/// (steps::check_fill): None, the aggregate (the one of `sq.agg` for a
/// name), `sq.fn.const(...)` for a text given as a constant that names an
/// aggregate, or the value as given. The GIL must be held.
/// @param value The value given.
/// @param constant Whether it was given to `sq.impute.constant`.
/// @return The setting.
nb::object fill_setting(nb::handle value, bool constant) {
    const steps::Fill fill = steps::check_fill(given_fill(value), constant);
    if (fill.named && fill.aggregate) {
        return nb::module_::import_("sqlearn.agg").attr(py_str(fill.aggregate->aggregate.name()));
    }
    if (fill.literal && !is_expression(value, expression_type())) {
        return to_python(*constant_from_python(value));
    }
    return nb::borrow(value);
}

/// Check an imputer's columns and fill value, and return each as the step
/// stores it: a dict's keys as its columns (refused beside other `cols=`, or
/// beside the indicator) and each of its values checked, or `cols` as given
/// and the value checked.
/// @param cols The columns given.
/// @param value The fill value, or a dict of column to fill value.
/// @param constant Whether the value was given to `sq.impute.constant`.
/// @param indicator The `indicator` setting, refused unless a bool
///     (steps::check_indicator).
/// @return `(cols, value)`.
nb::tuple impute_settings(nb::handle cols, nb::handle value, bool constant, nb::handle indicator) {
    return guarded([&] {
        const bool indicated = steps::check_indicator(classify(indicator));
        if (constant || !is_mapping(value)) {
            return nb::make_tuple(cols, fill_setting(value, constant));
        }
        steps::check_dict_indicator(indicated, [value] { return repr_text(value); });
        std::vector<std::string> keys;
        nb::list names;
        nb::dict stored;
        for (const auto &[key, one] : pairs_of(nb::borrow(value))) {
            const nb::str name = nb::str(key);
            keys.push_back(utf8(name, "column name"));
            names.append(name);
            stored[name] = fill_setting(one, false);
        }
        steps::check_dict_cols(
            keys, cols.is_none() ? std::nullopt : group::column_names(names_given(cols)),
            !cols.is_none(), [value] { return repr_text(value); },
            [cols] { return repr_text(cols); });
        return nb::make_tuple(names, stored);
    });
}

/// Return a fill value as the engine's imputer takes it, from a setting
/// `fill_setting` stored, checked again (a setting changed after it was made
/// is refused as when given). The GIL must be held.
/// @param setting The setting.
/// @return The fill value, built by the user's own build for one of the
///     user's own aggregates.
steps::Fill fill_of(nb::handle setting) {
    steps::Fill fill = steps::check_fill(given_fill(setting), false);
    if (fill.aggregate && fill.aggregate->aggregate.kind() == agg::Kind::user) {
        // The user's own build, called with the GIL taken back (the
        // compositor runs with it released), its expression bridged as G1's.
        fill.aggregate->build = [called = nb::borrow(setting)](expr::Tree x) {
            const nb::gil_scoped_acquire acquire;
            return from_python(called(to_python(*x)));
        };
    }
    return fill;
}

/// Return an imputer as the engine takes it, read from its settings. The
/// GIL must be held.
/// @param object The step.
/// @param settings Its `cols`, `keep` and `suffix`.
/// @return The C++ step: a dict's refuses the indicator.
std::unique_ptr<step::Step> impute_of(nb::handle object, Settings settings) {
    const nb::object value = nb::getattr(object, "value", py_str("median"));
    const bool indicator =
        steps::check_indicator(classify(nb::getattr(object, "indicator", nb::bool_(false))));
    if (!is_mapping(value)) {
        return std::make_unique<steps::Impute>(std::move(settings.cols), fill_of(value),
                                               settings.keep, std::move(settings.suffix),
                                               indicator);
    }
    std::vector<std::pair<std::string, steps::Fill>> by_column;
    for (const auto &[key, one] : pairs_of(value)) {
        by_column.emplace_back(utf8(nb::str(key), "column name"), fill_of(one));
    }
    return std::make_unique<steps::Impute>(std::move(by_column), settings.keep,
                                           std::move(settings.suffix), indicator);
}

/// Return the engine's own step a step's class names, its settings read from
/// the object. The GIL must be held.
/// @param object The step.
/// @param kind Its kind, as `native_kind` gives it.
/// @return The C++ step.
/// @throws core::Error For a kind the engine has no step of (a bug).
std::unique_ptr<step::Step> native_step(nb::handle object, std::string_view kind) {
    if (kind == "impute") {
        return impute_of(object, settings_of(object));
    }
    auto [cols, keep, suffix] = settings_of(object);
    if (kind == "scale.standard") {
        return std::make_unique<steps::Scale>(std::move(cols), keep, std::move(suffix),
                                              parts_of(object));
    }
    if (kind == "encode.onehot") {
        // An encoder takes no suffix: one set on the step is refused here.
        return std::make_unique<steps::OneHot>(std::move(cols), keep, suffix);
    }
    throw core::Error(std::format("the engine has no built-in step '{}'", kind),
                      "a class of sqlearn's names a step its engine does not build, a bug in "
                      "sqlearn",
                      "please report it at https://github.com/glaucis/sqlearn/issues");
}

/// A step applied to the columns it learned on: `inputs` gives those the data
/// holds, in the data's order, and every other method is the step's own.
class LearnedOn final : public step::Step {
public:
    /// Restrict a step to columns.
    /// @param inner The step.
    /// @param columns The columns it learned on.
    LearnedOn(std::unique_ptr<step::Step> inner, std::vector<std::string> columns)
        : inner_(std::move(inner)), columns_(std::move(columns)) {}
    LearnedOn(const LearnedOn &) = delete;
    LearnedOn(LearnedOn &&) = delete;
    LearnedOn &operator=(const LearnedOn &) = delete;
    LearnedOn &operator=(LearnedOn &&) = delete;
    ~LearnedOn() override = default;

    [[nodiscard]] std::string name() const override { return inner_->name(); }

    /// The columns it learned on, in the data's order, then any the data
    /// lacks, so the compositor refuses them, naming the step.
    [[nodiscard]] std::vector<std::string> inputs(const step::Schema &schema) const override {
        std::vector<std::string> out;
        for (const auto &field : schema) {
            if (std::ranges::find(columns_, field.name) != columns_.end()) {
                out.push_back(field.name);
            }
        }
        for (const auto &column : columns_) {
            if (std::ranges::find(schema, column, &step::Field::name) == schema.end()) {
                out.push_back(column);
            }
        }
        return out;
    }

    [[nodiscard]] step::Learns to_learn(const step::Field &x) const override {
        return inner_->to_learn(x);
    }

    [[nodiscard]] step::Applied to_apply(const step::Field &x,
                                         const step::Learned &learned) const override {
        return inner_->to_apply(x, learned);
    }

    void after_learn(const step::Values &values) const override { inner_->after_learn(values); }

    [[nodiscard]] bool learns() const override { return inner_->learns(); }

    [[nodiscard]] bool keep() const override { return inner_->keep(); }

    [[nodiscard]] std::optional<std::string> suffix() const override { return inner_->suffix(); }

    [[nodiscard]] std::optional<step::Kind> declared() const override { return inner_->declared(); }

    [[nodiscard]] bool declares_both_kinds() const override {
        return inner_->declares_both_kinds();
    }

    [[nodiscard]] std::optional<duckdb::LogicalType> creates() const override {
        return inner_->creates();
    }

    [[nodiscard]] bool keeps_inputs() const override { return inner_->keeps_inputs(); }

    [[nodiscard]] bool copies_inputs() const override { return inner_->copies_inputs(); }

    /// The columns it learned on, by name: those it reads.
    [[nodiscard]] std::optional<select::Selector> cols() const override {
        return select::Selector::cols(columns_);
    }

    [[nodiscard]] std::optional<std::string> identity() const override {
        return inner_->identity();
    }

    [[nodiscard]] std::optional<std::string>
    call(std::span<const std::pair<std::string, std::string>> settings) const override {
        return inner_->call(settings);
    }

private:
    std::unique_ptr<step::Step> inner_;
    std::vector<std::string> columns_;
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
        out = native_step(object, *kind);
    } else {
        out = std::make_unique<PyStep>(object);
    }
    if (columns) {
        return std::make_unique<LearnedOn>(std::move(out), *std::move(columns));
    }
    return out;
}

/// The lock every `learn` and `apply` holds from its read to its last call
/// on the session's connection: duckdb-python refuses a connection used by
/// two threads at once instead of waiting, so sqlearn's own runs wait for
/// each other here. Recursive, so a step's own method may learn another
/// step.
/// @return The process's one lock.
std::recursive_mutex &runs() {
    static std::recursive_mutex lock;
    return lock;
}

/// Hold `runs()`, waited for with the GIL released, so a thread holding the
/// lock can always take the GIL back. Made and dropped with the GIL held.
class RunLock {
public:
    RunLock() : lock_(runs(), std::defer_lock) {
        const nb::gil_scoped_release release;
        lock_.lock();
    }
    RunLock(const RunLock &) = delete;
    RunLock(RunLock &&) = delete;
    RunLock &operator=(const RunLock &) = delete;
    RunLock &operator=(RunLock &&) = delete;
    ~RunLock() = default;

private:
    std::unique_lock<std::recursive_mutex> lock_;
};

/// Read what a step learned, kept on it by `learn`.
/// @param step The step.
/// @return Its learned values, or null before `learn`.
const BoundLearned *learned_of(nb::handle step) {
    const nb::object held = nb::getattr(step, learned_attribute, nb::none());
    if (held.is_none() || !nb::isinstance<BoundLearned>(held)) {
        return nullptr;
    }
    return &nb::cast<const BoundLearned &>(held);
}

/// Refuse a step that learns and has not learned.
/// @param name The step's name.
[[noreturn]] void refuse_not_learned(const std::string &name) {
    throw core::StepError(std::format("{} has not learned yet.", name),
                          "apply writes in the values learn computes.",
                          std::format("{}.learn(data) first.", name), name, 1);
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

/// Return the steps of a list as the compositor sees them, each made with
/// the GIL held.
/// @param steps The steps.
/// @return Each, wrapped.
std::vector<std::unique_ptr<step::Step>> wrapped_steps(const nb::list &steps) {
    std::vector<std::unique_ptr<step::Step>> out;
    out.reserve(steps.size());
    for (const nb::handle one : steps) {
        out.push_back(as_step(one, std::nullopt));
    }
    return out;
}

/// Learn a chain of steps from data, in as few runs as the planner allows,
/// and keep what each learned on it.
/// @param steps The steps, in order.
/// @param data The data, any input `read` reads.
/// @return What the chain learned.
compose::Learning learn_steps(const nb::list &steps, const nb::object &data) {
    const RunLock run;
    const auto wrapped = wrapped_steps(steps);
    std::vector<const step::Step *> chain;
    chain.reserve(wrapped.size());
    for (const auto &one : wrapped) {
        chain.push_back(one.get());
    }
    const auto read = read_data(data, true);
    const auto con = session().connection();
    compose::Learning learning;
    {
        const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
        auto &connection = con->con.GetConnection();
        // DuckDB binds, plans and runs each run's statement; the steps' own
        // methods take the GIL back for their calls.
        const nb::gil_scoped_release release;
        const auto input = compose::input(connection, read.sql);
        learning = compose::learn_chain(connection, input, chain, session().inspections());
    }
    for (std::size_t at = 0; const nb::handle step : steps) {
        nb::setattr(step, learned_attribute,
                    nb::cast(BoundLearned::of_step(wrapped.at(at)->name(),
                                                   std::move(learning.values.at(at)),
                                                   learning.kinds.at(at))));
        ++at;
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
};

/// Return what `apply` writes in for a step.
/// @param step The step.
/// @return Its columns and values.
/// @throws core::StepError When the step learns and has not learned.
Applying applying(const nb::object &step) {
    const auto probe = as_step(step, std::nullopt);
    if (!probe->learns()) {
        return {};
    }
    const BoundLearned *learned = learned_of(step);
    if (learned == nullptr) {
        refuse_not_learned(probe->name());
    }
    Applying out{.columns = std::vector<std::string>(),
                 .values = *learned->values(),
                 .learned_as = learned->learned_as()};
    for (const auto &column : out.values) {
        out.columns->push_back(column.column);
    }
    return out;
}

/// Refuse data to apply that lacks a column the step learned on.
/// @param name The step's name.
/// @param columns The columns it learned on.
/// @param schema The data's columns.
/// @throws core::StepError Naming the first column missing.
void refuse_missing(const std::string &name, const std::vector<std::string> &columns,
                    const step::Schema &schema) {
    for (const auto &column : columns) {
        if (std::ranges::find(schema, column, &step::Field::name) != schema.end()) {
            continue;
        }
        std::string known;
        for (const auto &one : columns) {
            known += (known.empty() ? "" : ", ") + one;
        }
        throw core::StepError(
            std::format("{} learned on the column '{}', which the data to apply lacks.", name,
                        column),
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
    const RunLock run;
    std::vector<std::unique_ptr<step::Step>> wrapped;
    std::vector<step::Values> values;
    std::vector<std::optional<step::Kind>> kinds;
    std::optional<std::vector<std::string>> first;
    wrapped.reserve(steps.size());
    values.reserve(steps.size());
    kinds.reserve(steps.size());
    for (const nb::handle one : steps) {
        auto [columns, learned, learned_as] = applying(nb::borrow<nb::object>(one));
        kinds.push_back(learned_as);
        if (wrapped.empty()) {
            first = columns;
        }
        wrapped.push_back(as_step(one, std::move(columns)));
        values.push_back(std::move(learned));
    }
    std::vector<const step::Step *> chain;
    chain.reserve(wrapped.size());
    for (const auto &one : wrapped) {
        chain.push_back(one.get());
    }
    const auto read = read_data(data, false);
    const auto con = session().connection();
    std::string text;
    {
        const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
        auto &connection = con->con.GetConnection();
        // DuckDB binds the apply query and prints it; the steps' own methods
        // take the GIL back for their calls.
        const nb::gil_scoped_release release;
        const auto input = compose::input(connection, read.sql);
        if (first && !chain.empty()) {
            refuse_missing(chain.front()->name(), *first, input.schema);
        }
        compose::Inspections &memory = session().inspections();
        const auto statement =
            compose::apply_chain(connection, input, chain, values, false, &memory, kinds);
        // A relation's query checked and printed; a file's written from the
        // tree, bound once, by its COPY. Either refused, each step's stage
        // is bound alone, the last's too, to name the step refused (ADR
        // 0075), so a step's error reads the same whatever the output; a
        // file whose steps all bind failed as a file.
        try {
            if (to.file) {
                compose::write(connection, *statement, to.file->path, to.file->format);
            } else {
                text = compose::apply_sql(*statement, connection);
            }
        } catch (const core::UserError &) {
            (void)compose::apply_chain(connection, input, chain, values, true, &memory, kinds);
            throw;
        }
    }
    if (to.file) {
        return nb::object(py_str(to.file->path));
    }
    nb::object relation = nb::cast(con).attr("sql")(py_str(text));
    // The relation reads what the source registered: the source lives as
    // long as the relation does (the old `_hold`).
    (void)nb::module_::import_("weakref").attr("finalize")(relation, nb::cpp_function(&hold),
                                                           read.source);
    return hand_over(relation, to);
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
        return apply_steps(steps, data, out);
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
    return guarded([&] { return apply_steps(steps, data, out); });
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
        const auto wrapped = as_step(step, std::nullopt);
        const auto read = read_data(data, false);
        const auto con = session().connection();
        step::Kind kind = step::Kind::stable;
        {
            const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
            auto &connection = con->con.GetConnection();
            const nb::gil_scoped_release release;
            const auto input = compose::input(connection, read.sql);
            if (wrapped->declares_both_kinds()) {
                step::refuse_both_kinds(wrapped->name(), 1);
            }
            kind = compose::kind_of(*wrapped, input.schema, session().inspections());
        }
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
            refuse_not_learned(probe->name());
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
        return group::call_repr(kind_of(step), {}, settings);
    }
    if (settings.empty()) {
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

/// Print a step: its class and the settings that differ from their
/// defaults, read from its `__init__`'s parameters, then, once it has
/// learned something, the table of what it learned.
/// @param step The step.
/// @return The text.
std::string step_repr(const nb::object &step) {
    return guarded([&] {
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
        // The engine's own step prints as the call that builds it,
        // `sq.scale.standard(...)`; a user's as its class.
        auto text = call_of(step, settings);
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
    m.def("scale_settings", &scale_settings, nb::arg("center").none(), nb::arg("spread").none(),
          nb::arg("feature_range").none(),
          nb::sig("def scale_settings(center: object, spread: object, feature_range: object) -> "
                  "tuple[object, object, object]"),
          "Check a scaler's center, spread and feature_range, each as the step stores it.");
    m.def("impute_settings", &impute_settings, nb::arg("cols").none(), nb::arg("value").none(),
          nb::arg("constant"), nb::arg("indicator").none(),
          nb::sig("def impute_settings(cols: object, value: object, constant: bool, "
                  "indicator: object) -> tuple[object, object]"),
          "Check an imputer's indicator (a bool), columns and fill value (a dict of them\n"
          "too, refused with the indicator), each as the step stores it.");
    m.def("step_repr", &step_repr, nb::arg("step"), nb::sig("def step_repr(step: object) -> str"),
          "Return a step's settings, and the table of what it learned once it has.");
    m.def("_step_kind", &step_kind, nb::arg("step"), nb::arg("data"),
          "Return a step's kind over data, \"static\" or \"dynamic\": declared, remembered\n"
          "or inspected.");
    m.def("_step_declarations", &step_declarations, nb::arg("step"),
          "Return what a step declares: (kind, creates, keeps_inputs, copies_inputs).");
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
