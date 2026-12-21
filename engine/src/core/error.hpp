/// @file
/// sqlearn's own C++ errors: what failed, why, and the fix.
#pragma once

#include <cstdint>
#include <exception>
#include <source_location>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>

namespace sq::core {

/// Return the line that asks the user to report a bug of sqlearn's, the one
/// wording every error of sqlearn's own gives as (the start of) its fix.
/// @return "please report it at https://github.com/glaucis/sqlearn/issues".
[[nodiscard]] std::string report_line();

/// An error sqlearn's C++ raises on purpose. Its message says what failed;
/// why() and fix() are the two lines the user reads after it. The bindings
/// turn it into sqlearn.errors.InternalError.
class Error : public std::runtime_error {
public:
    /// Make an error from what failed, why, and the fix.
    /// @param what What failed, one sentence.
    /// @param why Why it failed.
    /// @param fix What the user can do about it.
    Error(const std::string &what, std::string why, std::string fix)
        : std::runtime_error(what), why_(std::move(why)), fix_(std::move(fix)) {}

    /// Return why it failed.
    /// @return The reason, without its "Why:" label.
    [[nodiscard]] const std::string &why() const noexcept { return why_; }

    /// Return the fix.
    /// @return The fix, without its "Fix:" label.
    [[nodiscard]] const std::string &fix() const noexcept { return fix_; }

private:
    std::string why_;
    std::string fix_;
};

/// A precondition of sqlearn's C++ was false: sqlearn called its own engine
/// wrongly, a bug in sqlearn. Thrown by SQ_EXPECTS.
class PreconditionError : public Error {
public:
    /// Make the error for `condition`, false at `where`.
    /// @param condition The condition's source text.
    /// @param where Where the condition was checked.
    PreconditionError(std::string_view condition, std::source_location where);

    /// Return the condition's source text.
    /// @return The condition, as written in the source.
    [[nodiscard]] const std::string &condition() const noexcept { return condition_; }

    /// Return where the condition was checked.
    /// @return The file, line and function of the check.
    [[nodiscard]] const std::source_location &where() const noexcept { return where_; }

private:
    std::string condition_;
    std::source_location where_;
};

/// A mistake of the user's, not of sqlearn's: what failed, why and the fix,
/// as sqlearn's one-line messages say them. The bindings turn it into
/// sqlearn.errors.SqlearnError.
class UserError : public std::runtime_error {
public:
    /// Make an error from its three sentences, each with its own full stop.
    /// @param what What failed.
    /// @param why Why it failed.
    /// @param fix What the user can do about it.
    UserError(std::string what, std::string why, std::string fix)
        : std::runtime_error(what), what_(std::move(what)), why_(std::move(why)),
          fix_(std::move(fix)) {}

    /// Return why it failed.
    /// @return The reason, without its "Why:" label.
    [[nodiscard]] const std::string &why() const noexcept { return why_; }

    /// Return the fix.
    /// @return The fix, without its "Fix:" label.
    [[nodiscard]] const std::string &fix() const noexcept { return fix_; }

    /// Return the message the user reads, on one line.
    /// @return "<what> Why: <why> Fix: <fix>".
    [[nodiscard]] std::string message() const { return what_ + " Why: " + why_ + " Fix: " + fix_; }

private:
    std::string what_;
    std::string why_;
    std::string fix_;
};

/// A user's error in one step of a pipeline, named by the step and its
/// position. The bindings turn it into sqlearn.errors.StepError.
class StepError : public UserError {
public:
    /// Make the error for a step.
    /// @param what What failed.
    /// @param why Why it failed.
    /// @param fix What the user can do about it.
    /// @param step The step's name.
    /// @param position The step's position in the pipeline, counting from 1;
    ///     0 for no position in a chain (a step's class refused when it is
    ///     made); a step alone is a chain of one, at 1.
    StepError(std::string what, std::string why, std::string fix, std::string step, int position)
        : UserError(std::move(what), std::move(why), std::move(fix)), step_(std::move(step)),
          position_(position) {}

    /// Return the step's name.
    /// @return The name given when the error was made.
    [[nodiscard]] const std::string &step() const noexcept { return step_; }

    /// Return the step's position.
    /// @return Its place in the pipeline, counting from 1; 0 for no position
    ///     in a chain.
    [[nodiscard]] int position() const noexcept { return position_; }

private:
    std::string step_;
    int position_;
};

/// A stop the user asked for, or one nothing should carry on past, raised
/// inside a step's own method: Python's KeyboardInterrupt, SystemExit or
/// MemoryError. Never a step's failure: whatever catches a step's failures
/// lets it through, and the bindings raise what it holds again.
class Stop : public std::exception {
public:
    /// Hold what stopped.
    /// @param inner The exception to raise again.
    explicit Stop(std::exception_ptr inner) noexcept : inner_(std::move(inner)) {}

    /// Return what stopped.
    /// @return The exception to raise again.
    [[nodiscard]] const std::exception_ptr &inner() const noexcept { return inner_; }

    [[nodiscard]] const char *what() const noexcept override { return "stopped"; }

private:
    std::exception_ptr inner_;
};

/// The warnings sqlearn's C++ can issue, each a class of sqlearn.errors.
enum class WarningKind : std::uint8_t {
    defaults_used,    ///< sqlearn.errors.DefaultsUsedWarning
    undefined_metric, ///< sqlearn.errors.UndefinedMetricWarning
    general,          ///< sqlearn.errors.SqlearnWarning, the base of the others
};

} // namespace sq::core
