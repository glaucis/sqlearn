/// @file
/// The step contract (spec §4.2 of docs/specs/archived/native-engine-g3-steps.md, ADR
/// 0075): what a C++ or Python step implements so the compositor can build
/// its SQL. `to_learn` describes, for one column, the aggregates to learn;
/// `to_apply` the expression that applies them, reading each learned value
/// through `Learned`, a reference to its slot while a chain learns and a
/// constant once known. `learn` and `apply`, the actions on data, are
/// sqlearn's own: `refuse_reserved` refuses a step that defines them.
#pragma once

#include "core/error.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"

#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/parser/parsed_expression.hpp"

// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <cstdint>
#include <exception>
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

namespace sq::step {

/// A column as a step sees it: its name and its type.
struct Field {
    std::string name;
    duckdb::LogicalType type;
};

/// The columns reaching a step, in their order.
using Schema = std::vector<Field>;

/// One value a step learns for a column: its name, the aggregate over the
/// column that computes it, and whether the step keeps it to itself.
struct Learn {
    std::string name;
    expr::Tree aggregate;
    /// Kept to the step: its `check_learned` and `after_learn` read it, then
    /// it is dropped, so nothing learned after (`.learned`, the values
    /// `apply` writes in) holds it. A check's value, such as the scaler's `infinite`.
    bool hidden = false;
};

/// A column's learned values, in the order `to_learn` gave them.
using Learns = std::vector<Learn>;

/// One output of `to_apply`: the column `<column>_<label>`, or the column
/// itself when the label is empty, and its expression.
struct Output {
    std::string label;
    expr::Tree expression;
    /// Its label is a category's name (an encoder's, ADR 0035 rule 4): the
    /// output is always created, `<column>_<label>`, an empty label giving
    /// `<column>_`; never the column itself, and `keep` leaves its label.
    bool category = false;
};

/// What `to_apply` gives: one expression, which replaces the column, or
/// outputs (a mapping's items in order, or pairs).
using Applied = std::variant<expr::Tree, std::vector<Output>>;

/// Return a deep copy of what `to_apply` gave.
/// @param applied One expression or outputs.
/// @return The same, every tree copied.
[[nodiscard]] Applied copied(const Applied &applied);

/// What a step learned for one column: each name and its value, in the order
/// `to_learn` gave them.
struct ColumnValues {
    std::string column;
    std::vector<std::pair<std::string, duckdb::Value>> values;
};

/// What a step learned, by column in its input order.
using Values = std::vector<ColumnValues>;

/// A column's learned values as `to_apply` sees them: each an expression,
/// by its name; for a dynamic step, once known, each a value too.
class Learned {
public:
    /// Return learned values that are references into a learn stage, as a
    /// chain sees them while it learns.
    /// @param stage The learn stage's name.
    /// @param slots Each learned name and the stage's column holding it.
    /// @return Each name reading as `"<stage>"."<slot>"`.
    [[nodiscard]] static Learned
    references(std::string_view stage, std::span<const std::pair<std::string, std::string>> slots);

    /// Return stand-ins for learned values, as an inspection asks `to_apply`
    /// with them: each a reference into a learn stage, or a constant of its
    /// own (kept as a value too, as `constants` keeps it).
    /// @param stage The learn stage's name.
    /// @param slots Each learned name and the stage's column holding it.
    /// @param constants For each slot, its constant, or nothing for a
    ///     reference; as many as the slots.
    /// @return Each name reading as its constant or `"<stage>"."<slot>"`.
    [[nodiscard]] static Learned
    stand_ins(std::string_view stage, std::span<const std::pair<std::string, std::string>> slots,
              std::span<const std::optional<duckdb::Value>> constants);

    /// Return learned values that are known, as an apply query writes them
    /// in.
    /// @param values A column's learned values.
    /// @param as_values Whether `to_apply` takes them as values, not
    ///     expressions: a dynamic step's (spec §4.2), which may build its
    ///     names and SQL from them (`if learned.std == 0`).
    /// @return Each name reading as a constant of its value's exact type,
    ///     each kept as a value too.
    [[nodiscard]] static Learned constants(const ColumnValues &values, bool as_values = false);

    /// Return whether `to_apply` takes the values as values (a dynamic
    /// step's, once known), not as expressions.
    /// @return True for values.
    [[nodiscard]] bool as_values() const { return as_values_; }

    /// Return a learned value's expression; the read is recorded
    /// (`was_read`).
    /// @param name The learned name.
    /// @return Its expression, owned by this object.
    /// @throws core::StepError When nothing of that name was learned.
    [[nodiscard]] const duckdb::ParsedExpression &operator[](std::string_view name) const;

    /// Return a learned value itself, when it is known; the read is
    /// recorded (`was_read`).
    /// @param name The learned name.
    /// @return The value, owned by this object; null for a reference or a
    ///     name nothing learned.
    [[nodiscard]] const duckdb::Value *value(std::string_view name) const;

    /// Return whether `to_apply` read a learned value: an inspection's
    /// doubt (#126), since a step reading none cannot branch on one.
    /// @return True once `operator[]`, `value` or `note_read` was called
    ///     since it was made or `forget_reads`.
    [[nodiscard]] bool was_read() const { return read_; }

    /// Record a read made where this object does not see it: by Python,
    /// through the bindings' own copy of the values.
    void note_read() const { read_ = true; }

    /// Forget the reads so far: the bindings read every value to hand it to
    /// Python, which is no read of the step's.
    void forget_reads() const { read_ = false; }

    /// Return the learned names.
    /// @return Each name, in the order given.
    [[nodiscard]] std::vector<std::string> names() const;

private:
    /// One learned value: its name, its expression and, when known, itself.
    struct Entry {
        std::string name;
        expr::Tree expression;
        std::optional<duckdb::Value> value;
    };

    /// Return the entry of a name.
    /// @param name The learned name.
    /// @return Its entry, or null.
    [[nodiscard]] const Entry *find(std::string_view name) const;

    std::vector<Entry> entries_;
    bool as_values_ = false;
    /// Whether a value was read (`was_read`): a record, not the values'
    /// state, so kept by a const object.
    mutable bool read_ = false;
};

/// Whether a step's output columns are known before it learns (ADR 0028,
/// spec §4.2): a static step's do not depend on its learned values, a
/// dynamic step's do (a one-hot encoder's columns are its categories).
/// `static` is a keyword, so the C++ name is `stable`; Python's attribute is
/// `static`.
enum class Kind : std::uint8_t {
    stable,  ///< Its outputs are known before it learns.
    dynamic, ///< Its outputs depend on what it learns.
};

/// The contract a C++ or Python step implements.
class Step {
public:
    Step() = default;
    Step(const Step &) = delete;
    Step(Step &&) = delete;
    Step &operator=(const Step &) = delete;
    Step &operator=(Step &&) = delete;
    virtual ~Step() = default;

    /// Return the step's default name.
    /// @return The name a pipeline gives it unless told otherwise.
    [[nodiscard]] virtual std::string name() const = 0;

    /// Return the columns the step reads.
    /// @param schema The columns reaching it.
    /// @return The names of those it reads, in their order.
    [[nodiscard]] virtual std::vector<std::string> inputs(const Schema &schema) const = 0;

    /// Return what to learn for one column.
    /// @param x The column.
    /// @return Each learned name and its aggregate; empty when the step
    ///     learns nothing.
    [[nodiscard]] virtual Learns to_learn(const Field &x) const = 0;

    /// Return how to apply the step to one column.
    /// @param x The column.
    /// @param learned The column's learned values.
    /// @return One expression replacing the column, or its outputs.
    [[nodiscard]] virtual Applied to_apply(const Field &x, const Learned &learned) const = 0;

    /// Refuse what the step learned when the data makes it meaningless
    /// (every value missing, infinity), once after learning, before any
    /// step is told. Does nothing unless overridden. In a pipeline each
    /// step's values are checked in the chain's order, so the first step
    /// whose data is refused is the one named, with its own fault.
    /// @param values What it learned, by column.
    /// @throws core::StepError Naming the fault.
    virtual void check_learned(const Values &values) const { (void)values; }

    /// Be told what the step learned, once after learning; a step of the
    /// user's checks its values here. Does nothing unless overridden. In a
    /// pipeline every step's values are read and checked first
    /// (`check_learned`), then each step is told, the last step first, so a
    /// later step's refusal leaves no earlier step told.
    /// @param values What it learned, by column.
    virtual void after_learn(const Values &values) const { (void)values; }

    /// Return whether the step learns anything.
    /// @return False for a step with no `to_learn`.
    [[nodiscard]] virtual bool learns() const = 0;

    /// Return whether the step keeps each column it reads under its own name
    /// and adds its outputs beside it (ADR 0035, rule 5). False unless
    /// overridden.
    /// @return The `keep` setting.
    [[nodiscard]] virtual bool keep() const { return false; }

    /// Return the label of the output a kept column gets, in place of the
    /// step's name (ADR 0035, rule 5: `suffix="z"` gives `age_z`). Nothing
    /// unless overridden.
    /// @return The `suffix` setting, or nothing.
    [[nodiscard]] virtual std::optional<std::string> suffix() const { return std::nullopt; }

    /// Return whether the step learns an exact median, the one aggregate
    /// `approx=True` makes close but not exact, so running out of memory in
    /// its sort may offer that (ADR 0078). Told by the step's own settings,
    /// never its SQL: an exact quantile or IQR sorts the same way and takes
    /// no `approx`. False unless overridden.
    /// @return Whether it does.
    [[nodiscard]] virtual bool learns_exact_median() const { return false; }

    /// Refuse settings of the step that contradict one another, beyond the
    /// `suffix` without `keep` every step is checked for
    /// (`refuse_suffix_without_keep`). Nothing unless overridden.
    /// @param step The step's name.
    /// @throws core::StepError When its settings contradict one another,
    ///     naming no position (0): whoever knows the step's position names it.
    virtual void refuse_own_settings(std::string_view step) const { (void)step; }

    /// Return the kind the step declares (ADR 0075): trusted, so the step is
    /// not inspected. Nothing unless overridden.
    /// @return Its kind, or nothing: the step is inspected.
    [[nodiscard]] virtual std::optional<Kind> declared() const { return std::nullopt; }

    /// Return whether the step declares both kinds, which contradict each
    /// other: the planner refuses it (`refuse_both_kinds`). False unless
    /// overridden; a Python step's `static` and `dynamic` both true say so.
    /// @return Whether both are declared.
    [[nodiscard]] virtual bool declares_both_kinds() const { return false; }

    /// Return the type of the columns a dynamic step creates, the planner's
    /// only knowledge of them before the step learns (ADR 0074). Nothing
    /// unless overridden.
    /// @return The type, or nothing.
    [[nodiscard]] virtual std::optional<duckdb::LogicalType> creates() const {
        return std::nullopt;
    }

    /// Return the selector the step was given as `cols`, the planner's
    /// knowledge of which columns it reads before an earlier dynamic step
    /// has learned the names of those it creates (ADR 0074). Nothing unless
    /// overridden: the planner then counts the step as reading every column
    /// reaching it, whatever `inputs` chooses among them, and as depending on
    /// every step before it.
    /// @return The selector, or nothing when none was given.
    [[nodiscard]] virtual std::optional<select::Selector> cols() const { return std::nullopt; }

    /// Return whether a dynamic step's outputs include each column it reads
    /// under its own name, so a later reader of that column waits for the
    /// run after it learns. False unless overridden.
    /// @return The declaration.
    [[nodiscard]] virtual bool keeps_inputs() const { return false; }

    /// Return whether `keeps_inputs` is the step's own statement, so a
    /// dynamic step that writes a column it reads back under its own name
    /// while it says false is refused. A Python step that leaves
    /// `keeps_inputs` unset makes no statement: its false is the planner's
    /// guess, and a column it writes back is one of the columns it creates.
    /// True unless overridden.
    /// @return Whether it is stated.
    [[nodiscard]] virtual bool declares_keeps_inputs() const { return true; }

    /// Return whether a dynamic step with `keep` also creates a copy of each
    /// column it reads, of that column's own type (`creates` then types only
    /// the other columns it creates). False unless overridden.
    /// @return The declaration.
    [[nodiscard]] virtual bool copies_inputs() const { return false; }

    /// Return the type a dynamic step writes a column it reads back as
    /// (`keeps_inputs`), or copies it as (`copies_inputs`), which the planner
    /// gives that column and the check of its declarations expects. The
    /// column's own type unless overridden: a Python step's declarations
    /// always mean the same name and the same type.
    /// @param x The column it reads; its name "" for a group of columns an
    ///     earlier dynamic step creates, whose names are not known yet.
    /// @return The type.
    [[nodiscard]] virtual duckdb::LogicalType kept_type(const Field &x) const { return x.type; }

    /// Return the step's identity: its class and its settings, the key under
    /// which an inspection's answer is remembered for the session. Two steps
    /// of one identity must inspect alike. Nothing unless overridden.
    /// @return The identity, or nothing: the step is never remembered, and
    ///     inspected each time it is asked.
    [[nodiscard]] virtual std::optional<std::string> identity() const { return std::nullopt; }

    /// Return the shortest call that rebuilds the step, for its `repr`, when
    /// the step picks it (`sq.impute.median(cols='age')`). Nothing unless
    /// overridden: the step prints as its kind called with its settings by
    /// keyword.
    /// @param settings The settings differing from their defaults, each its
    ///     name and `repr`, in the order of the step's parameters.
    /// @return The call, or nothing.
    [[nodiscard]] virtual std::optional<std::string>
    call(std::span<const std::pair<std::string, std::string>> settings) const {
        (void)settings;
        return std::nullopt;
    }

    /// Return the call that builds the step as its `repr` prints it
    /// (`sq.impute.median(cols='age')`), which a report of sqlearn's bug
    /// names. The step's name unless overridden: the bindings give each step
    /// its `repr`'s call.
    /// @return The call.
    [[nodiscard]] virtual std::string call() const { return name(); }

    /// Return whether the step is sqlearn's own, so a failure of its SQL is
    /// sqlearn's bug, never the user's mistake. True unless overridden; a
    /// Python step's is false.
    /// @return Whether it is built in.
    [[nodiscard]] virtual bool built_in() const { return true; }
};

/// Return a DuckDB type as the selectors read it: its printed name and its
/// id, as Python's `DuckDBPyType` gives them.
/// @param type The type.
/// @return The same type, for `select::Selector::may_match`.
[[nodiscard]] select::Type selectable(const duckdb::LogicalType &type);

/// Return a step's schema as the selectors read it, each type as
/// `selectable` gives it.
/// @param schema The columns reaching a step.
/// @return The same columns, for `select::Selector::resolve`.
[[nodiscard]] select::Schema selectable(const Schema &schema);

/// Return the error for reading a learned name nothing learned: the one
/// message `Learned::operator[]` and the bindings' learned values raise.
/// @param name The name read.
/// @param names The names learned, in order.
/// @return The error, naming no step (position 0, no position in a chain):
///     whoever knows the step names it.
[[nodiscard]] core::StepError nothing_learned(std::string_view name,
                                              std::span<const std::string> names);

/// Return a column's outputs, labelled as a step's `keep` and `suffix` say
/// (ADR 0035, rules 1 and 5; the old `output_labels`): one expression is the
/// column itself (label ""), or, with `keep`, the output labelled `suffix`,
/// else the step's name; outputs keep their own labels, the column itself's
/// ("") becoming `suffix` or the step's name with `keep`, since the kept
/// column is then the column itself. A category's label, empty too, is kept
/// as it is (`Output::category`).
/// @param applied What `to_apply` gave for the column.
/// @param step The step's name, the default label of a kept column's output.
/// @param keep Whether the column is kept.
/// @param suffix The label replacing the step's name with `keep`.
/// @return The outputs, in order.
[[nodiscard]] std::vector<Output> labelled(Applied applied, std::string_view step, bool keep,
                                           const std::optional<std::string> &suffix);

/// Refuse a `suffix` given without `keep`: it names the column `keep` adds,
/// so alone it would be ignored. Refuse an empty `suffix` too: it names
/// nothing, and an empty label means the column itself.
/// @param step The step's name.
/// @param keep The `keep` setting.
/// @param suffix The `suffix` setting.
/// @throws core::StepError When `suffix` is empty, or given without `keep`, naming no
///     position (0): whoever knows the step's position names it.
void refuse_suffix_without_keep(std::string_view step, bool keep,
                                const std::optional<std::string> &suffix);

/// Refuse a step declaring both kinds, static and dynamic, which contradict
/// each other (the old `plan`'s refusal, its text kept).
/// @param step The step's name.
/// @param position Its position in the chain, from 1.
/// @throws core::StepError Always, naming the step and its position.
[[noreturn]] void refuse_both_kinds(std::string_view step, int position);

/// A step declared static whose `to_apply` needed a learned value on
/// references (ADR 0075): thrown by the bindings, which know the name read
/// but not the step's position; whoever calls the step turns it into a
/// `core::StepError` naming both (`refuse_declared_static`).
class NeedsLearned : public std::exception {
public:
    /// Say what it needed.
    /// @param name The learned name read last.
    /// @param loops Whether it looped over it (a TypeError), else used it.
    NeedsLearned(std::string name, bool loops) : name_(std::move(name)), loops_(loops) {}

    /// Return the learned name.
    /// @return It.
    [[nodiscard]] const std::string &name() const noexcept { return name_; }

    /// Return whether it looped over the value.
    /// @return True for a loop.
    [[nodiscard]] bool loops() const noexcept { return loops_; }

    [[nodiscard]] const char *what() const noexcept override {
        return "a step declared static needs a learned value";
    }

private:
    std::string name_;
    bool loops_;
};

/// A step's `to_apply` answered the same stand-ins differently in two calls
/// (#126): thrown by the inspection, which does not know the step's
/// position; whoever placed the step turns it into a `core::StepError`
/// naming both (`refuse_nondeterministic`).
class Nondeterministic : public std::exception {
public:
    [[nodiscard]] const char *what() const noexcept override {
        return "a step's to_apply answered the same learned values differently";
    }
};

/// Refuse a step whose `to_apply` gave two different answers to the same
/// learned values: sqlearn calls it more than once, so no answer of it
/// could be trusted.
/// @param step The step's name.
/// @param position Its position in the chain, from 1.
/// @throws core::StepError Always, naming the step and its position.
[[noreturn]] void refuse_nondeterministic(std::string_view step, int position);

/// A step's own method raised an ordinary exception (a Python step's
/// `Exception`, never an interrupt): thrown by the bindings, which know the
/// method and what was raised but not the step's position; whoever calls the
/// step turns it into a `core::StepError` naming both (`refuse_raised`), the
/// original kept for the bindings to chain as the error's cause.
class Raised : public std::exception {
public:
    /// Say what was raised.
    /// @param method The method: `to_learn`, `to_apply`, `after_learn` or
    ///     `inputs`.
    /// @param type The exception's type's name, such as `ValueError`.
    /// @param message The first line of its message.
    /// @param original The exception as it was raised, for the cause.
    Raised(std::string method, std::string type, std::string message,
           std::exception_ptr original) noexcept
        : method_(std::move(method)), type_(std::move(type)), message_(std::move(message)),
          original_(std::move(original)) {}

    /// Return the method that raised.
    /// @return Its name.
    [[nodiscard]] const std::string &method() const noexcept { return method_; }

    /// Return the type raised.
    /// @return Its name.
    [[nodiscard]] const std::string &type() const noexcept { return type_; }

    /// Return the first line of its message.
    /// @return It.
    [[nodiscard]] const std::string &message() const noexcept { return message_; }

    /// Return the exception as it was raised.
    /// @return It.
    [[nodiscard]] const std::exception_ptr &original() const noexcept { return original_; }

    [[nodiscard]] const char *what() const noexcept override {
        return "a step's own method raised";
    }

private:
    std::string method_;
    std::string type_;
    std::string message_;
    std::exception_ptr original_;
};

/// Refuse a step whose own method raised (the old `_diagnose`'s message, in
/// the what/Why/Fix form). Call it while handling the `Raised`: the error
/// thrown carries it nested (`std::throw_with_nested`), so the bindings
/// chain the original as its cause.
/// @param step The step's name.
/// @param position Its position in the chain, from 1.
/// @param raised What it raised.
/// @throws core::StepError Always, naming the step and its position.
[[noreturn]] void refuse_raised(std::string_view step, int position, const Raised &raised);

/// Refuse a step declared static whose `to_apply` needs a learned value
/// (the old `_diagnose`'s message, its text kept).
/// @param step The step's name.
/// @param position Its position in the chain, from 1.
/// @param needs What it needed.
/// @throws core::StepError Always, naming the step and its position.
[[noreturn]] void refuse_declared_static(std::string_view step, int position,
                                         const NeedsLearned &needs);

/// Refuse a step's class that defines `learn` or `apply`, the actions on
/// data, which are sqlearn's own.
/// @param class_name The class's name.
/// @param defined The names the class defines.
/// @throws core::StepError For the first of `learn`, `apply` it defines.
void refuse_reserved(std::string_view class_name, std::span<const std::string> defined);

/// Refuse a class extending one of sqlearn's own steps (such as the standard
/// scaler): such a step learns and applies in the engine, so the subclass's
/// methods would never be called, and its answers would silently be the
/// engine's (ADR 0046).
/// @param class_name The new class's name.
/// @param base_name The name of the step of sqlearn's own it extends.
/// @throws core::StepError Always, naming the new class (position 0).
[[noreturn]] void refuse_builtin_subclass(std::string_view class_name, std::string_view base_name);

/// Refuse a method of `sq.Step` asked of one of sqlearn's own steps from
/// Python (`to_apply`, `after_learn`): the step builds its SQL and checks its
/// values in the engine, so a Python answer would not be what it does.
/// @param step The step's name, such as `standard`.
/// @param method The method asked.
/// @throws core::StepError Always, naming the step (position 0).
[[noreturn]] void refuse_builtin_method(std::string_view step, std::string_view method);

} // namespace sq::step
