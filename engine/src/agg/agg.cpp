/// @file
/// The aggregates' catalogue and the old checks of their params, each
/// refusal a core::UserError with the old module's message.
#include "agg/agg.hpp"

#include "core/error.hpp"

#include <algorithm>
#include <array>
#include <charconv>
#include <cmath>
#include <cstddef>
#include <format>
#include <functional>
#include <iterator>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

namespace sq::agg {

/// How a param's value is checked.
enum class Check : unsigned char {
    /// A number between 0 and 1 (the old `_check_q`).
    q,
    /// A pair of such numbers, low first (the old `_check_pair`).
    pair,
    /// One of the methods built (the old `_check_method`).
    method,
    /// True or False (the old `_check_approx`).
    approx,
    /// None: a user's param kept as given.
    none,
    /// The user's own check, run by the bindings.
    own,
};

struct Aggregate::Default {
    /// The param's name.
    std::string name;
    /// Its default; nothing when it must be given.
    Value value;
    /// How a value given is checked.
    Check check;
};

struct Aggregate::Spec {
    /// The name after `sq.agg.`.
    std::string name;
    /// Which aggregate it is.
    Kind kind = Kind::user;
    /// Whether it needs numbers.
    bool numeric_only = true;
    /// The params it takes, sorted by name.
    std::vector<Default> defaults;
};

namespace {

/// The number of aggregates in the catalogue.
constexpr std::size_t catalogue_size = 14;

/// Return the catalogue's specs, sorted by name.
/// @return The specs, made once.
const std::array<std::shared_ptr<const Aggregate::Spec>, catalogue_size> &specs() {
    using Spec = Aggregate::Spec;
    static const std::array<Spec, catalogue_size> each{
        Spec{"approx_quantile", Kind::approx_quantile, true, {{"q", Value{}, Check::q}}},
        Spec{"count", Kind::count, false, {}},
        Spec{"distinct", Kind::distinct, false, {}},
        Spec{"iqr", Kind::iqr, true, {{"q", Value{Pair{0.25, 0.75}}, Check::pair}}},
        Spec{"max", Kind::max, false, {}},
        Spec{"maxabs", Kind::maxabs, true, {}},
        Spec{"mean", Kind::mean, true, {}},
        Spec{"median", Kind::median, true, {{"approx", Value{false}, Check::approx}}},
        Spec{"min", Kind::min, false, {}},
        Spec{"mode", Kind::mode, false, {}},
        Spec{"quantile",
             Kind::quantile,
             true,
             {{"method", Value{std::string(methods.at(0))}, Check::method},
              {"q", Value{}, Check::q}}},
        Spec{"range", Kind::range, true, {}},
        Spec{"std", Kind::std, true, {}},
        Spec{"var", Kind::var, true, {}},
    };
    // Shared without an owner: the specs live as long as the process.
    static const auto all = [] {
        std::array<std::shared_ptr<const Spec>, catalogue_size> out;
        std::ranges::transform(each, out.begin(), [](const Spec &spec) {
            return std::shared_ptr<const Spec>(std::shared_ptr<const Spec>{}, &spec);
        });
        return out;
    }();
    return all;
}

/// Return the catalogue's aggregates, in the specs' order.
/// @return The aggregates, made once.
const std::vector<Aggregate> &catalogue() {
    static const std::vector<Aggregate> all = [] {
        std::vector<Aggregate> out;
        out.reserve(catalogue_size);
        for (const auto &spec : specs()) {
            out.emplace_back(spec);
        }
        return out;
    }();
    return all;
}

/// A finite float's shortest decimal digits: it is `sign` 0.`digits` times
/// ten to the power `point`.
struct Decimal {
    /// "-" for a negative float (-0.0 included), else empty.
    std::string sign;
    /// The shortest digits that read back as the float, the first not zero
    /// (but for zero itself).
    std::string digits;
    /// Where the decimal point falls.
    int point = 0;
};

/// Return a finite float's shortest decimal digits.
/// @param number The float, finite.
/// @return Its digits, sign and point.
Decimal shortest(double number) {
    // The shortest round trip in scientific notation, "-1.2345e-05", is
    // under 32 characters.
    constexpr std::size_t room = 32;
    std::array<char, room> buffer{};
    const auto written =
        std::to_chars(std::to_address(buffer.begin()), std::to_address(buffer.end()), number,
                      std::chars_format::scientific);
    std::string_view text(std::to_address(buffer.begin()), written.ptr);
    Decimal out;
    if (text.starts_with('-')) {
        out.sign = "-";
        text.remove_prefix(1);
    }
    const auto e = text.find('e');
    std::ranges::copy_if(text.substr(0, e), std::back_inserter(out.digits),
                         [](char c) { return c != '.'; });
    // The exponent: a sign, then its digits.
    const auto exponent_text = text.substr(e + 1);
    int exponent = 0;
    for (const char c : exponent_text.substr(1)) {
        constexpr int ten = 10;
        exponent = (exponent * ten) + (c - '0');
    }
    out.point = (exponent_text.starts_with('-') ? -exponent : exponent) + 1;
    return out;
}

/// Return a float as Python's `repr` writes it: the shortest digits that
/// read back as it, in positional notation for a decimal exponent from -4
/// to 16 (`1000000000000000.0`, `0.0001`), else in scientific notation
/// (`1e+16`, `1e-05`), as `float.__repr__` chooses.
/// @param number The float.
/// @return Its `repr`.
std::string float_repr(double number) {
    if (std::isnan(number)) {
        return "nan";
    }
    if (std::isinf(number)) {
        return number > 0 ? "inf" : "-inf";
    }
    const auto [sign, digits, point] = shortest(number);
    constexpr int lowest_positional = -4;
    constexpr int highest_positional = 16;
    if (point <= lowest_positional || point > highest_positional) {
        const std::string mantissa =
            digits.size() > 1 ? digits.substr(0, 1) + "." + digits.substr(1) : digits;
        const int exponent = point - 1;
        return std::format("{}{}e{}{:02}", sign, mantissa, exponent < 0 ? '-' : '+',
                           exponent < 0 ? -exponent : exponent);
    }
    const auto size = static_cast<int>(digits.size());
    if (point <= 0) {
        return sign + "0." + std::string(static_cast<std::size_t>(-point), '0') + digits;
    }
    if (point >= size) {
        return sign + digits + std::string(static_cast<std::size_t>(point - size), '0') + ".0";
    }
    const auto at = static_cast<std::size_t>(point);
    return sign + digits.substr(0, at) + "." + digits.substr(at);
}

/// Return a text as Python's `repr` writes it, for the plain texts sqlearn
/// gives (a backslash, a quote and the control characters escaped).
/// @param text The text.
/// @return It in quotes.
std::string text_repr(std::string_view text) {
    const bool double_quoted =
        text.find('\'') != std::string_view::npos && text.find('"') == std::string_view::npos;
    const char quote = double_quoted ? '"' : '\'';
    std::string out(1, quote);
    for (const char c : text) {
        if (c == '\\' || c == quote) {
            out += '\\';
            out += c;
        } else if (c == '\n') {
            out += "\\n";
        } else if (c == '\r') {
            out += "\\r";
        } else if (c == '\t') {
            out += "\\t";
        } else if (constexpr unsigned char space = 0x20, del = 0x7f;
                   static_cast<unsigned char>(c) < space || static_cast<unsigned char>(c) == del) {
            out += std::format("\\x{:02x}", static_cast<unsigned char>(c));
        } else {
            out += c;
        }
    }
    out += quote;
    return out;
}

/// Return a fixed text as a repr.
/// @param text The text.
/// @return A repr giving it.
Repr shows(std::string text) {
    return [text = std::move(text)] { return text; };
}

/// Return a number checked as a q: between 0 and 1.
/// @param name The aggregate's name.
/// @param item The value.
/// @return The number.
/// @throws core::UserError When it is no number between 0 and 1.
double check_q(std::string_view name, const Given::Item &item) {
    if (item.is != Given::Is::number || !(item.number >= 0.0 && item.number <= 1.0)) {
        throw core::UserError(
            std::format("sq.agg.{} got q={}, which is not a number between 0 and 1.", name,
                        item.repr()),
            "q is the share of the values at or below the quantile.",
            std::format("give q as a number such as sq.agg.{}(q=0.9).", name));
    }
    return item.number;
}

/// Return a pair checked as two q's, low first.
/// @param name The aggregate's name.
/// @param given The param.
/// @return The pair.
/// @throws core::UserError When it is no list or tuple of two numbers
///     between 0 and 1, low first.
Pair check_pair(std::string_view name, const Given &given) {
    if (given.value.is != Given::Is::sequence || given.items.size() != 2) {
        throw core::UserError(
            std::format("sq.agg.{} got q={}, which is not a pair.", name, given.value.repr()),
            "the spread is between a low and a high quantile.",
            std::format("give sq.agg.{}(q=(0.25, 0.75)).", name));
    }
    const double low = check_q(name, given.items.at(0));
    const double high = check_q(name, given.items.at(1));
    if (low > high) {
        throw core::UserError(
            std::format("sq.agg.{} got q={}, a pair whose low quantile is above its high one.",
                        name, given.value.repr()),
            "the spread is the high one less the low one.",
            std::format("give the low one first, such as sq.agg.{}(q=(0.25, 0.75)).", name));
    }
    return {low, high};
}

/// Return a method checked as one of those built.
/// @param name The aggregate's name.
/// @param item The value.
/// @return The method.
/// @throws core::UserError When it is not one of them.
std::string check_method(std::string_view name, const Given::Item &item) {
    if (item.is != Given::Is::text || std::ranges::find(methods, item.text) == methods.end()) {
        throw core::UserError(
            std::format("sq.agg.{} got method={}, which is not built.", name, item.repr()),
            std::format("the methods built are {} and {}, by numpy's names.",
                        text_repr(methods.at(0)), text_repr(methods.at(1))),
            "use one of them.");
    }
    return item.text;
}

/// Return an approx checked as a bool.
/// @param name The aggregate's name.
/// @param item The value.
/// @return The bool.
/// @throws core::UserError When it is no bool.
bool check_approx(std::string_view name, const Given::Item &item) {
    if (item.is != Given::Is::boolean) {
        throw core::UserError(
            std::format("sq.agg.{} got approx={}, which is not True or False.", name, item.repr()),
            "approx chooses between the exact median and DuckDB's approximate one.",
            "give approx=True or approx=False.");
    }
    return item.boolean;
}

/// Return a param's value checked as its default says.
/// @param name The aggregate's name.
/// @param check The check.
/// @param given The param.
/// @param own The user's own checks.
/// @return The value, normalised.
/// @throws core::Error When the check is the user's own and `own` is empty.
Value checked(std::string_view name, Check check, const Given &given,
              const Aggregate::OwnCheck &own) {
    switch (check) {
    case Check::none:
        return given.as_given;
    case Check::own:
        if (!own) {
            throw core::Error(
                std::format("sq.agg.{}'s param {} has a check of the user's own, not given", name,
                            given.name),
                "the bindings run a user's own checks, and gave none, a bug in sqlearn",
                "please report it at https://github.com/glaucis/sqlearn/issues");
        }
        return own(given);
    case Check::q:
        return check_q(name, given.value);
    case Check::pair:
        return check_pair(name, given);
    case Check::method:
        return check_method(name, given.value);
    case Check::approx:
        return check_approx(name, given.value);
    }
    return {};
}

/// Mix one hash into another.
/// @param seed The hash so far.
/// @param value The hash to mix in.
/// @return Both mixed.
std::size_t mix(std::size_t seed, std::size_t value) {
    constexpr std::size_t golden = 0x9e3779b97f4a7c15ULL;
    constexpr std::size_t left = 6;
    constexpr std::size_t right = 2;
    return seed ^ (value + golden + (seed << left) + (seed >> right));
}

/// Return the hash of a number, -0.0 as 0.0, as equality compares them.
/// @param number The number.
/// @return Its hash.
std::size_t number_hash(double number) {
    return std::hash<double>{}(number == 0.0 ? 0.0 : number);
}

/// The alternative a value is hashed as: a bool as a number.
/// @param value The value.
/// @return Its alternative's index, a bool's that of a number.
std::size_t hashed_as(const Value &value) {
    return std::holds_alternative<bool>(value) ? Value{0.0}.index() : value.index();
}

/// Refuse a param an aggregate does not take: the first such in sorted
/// order, as the old code sorted them.
/// @param spec The aggregate's spec.
/// @param given The params given.
/// @throws core::UserError When one is not among its defaults.
void refuse_unknown(const Aggregate::Spec &spec, std::span<const Given> given) {
    const auto takes_it = [&spec](const Given &each) {
        return std::ranges::find(spec.defaults, each.name, &Aggregate::Default::name) !=
               spec.defaults.end();
    };
    const Given *unknown = nullptr;
    for (const Given &each : given) {
        if (!takes_it(each) && (unknown == nullptr || each.name.compare(unknown->name) < 0)) {
            unknown = &each;
        }
    }
    if (unknown == nullptr) {
        return;
    }
    std::string takes;
    for (const auto &each : spec.defaults) {
        takes += (takes.empty() ? "" : ", ") + text_repr(each.name);
    }
    const std::string name = unknown->name_repr();
    throw core::UserError(
        std::format("sq.agg.{} got the param {}, which it does not take.", spec.name, name),
        std::format("the params it takes are: {}.", takes.empty() ? "none" : takes),
        std::format("remove {}.", name));
}

} // namespace

bool same(const Value &left, const Value &right) {
    using Held = std::shared_ptr<const Object>;
    if (const auto *object = std::get_if<Held>(&left)) {
        return (*object)->equals(right);
    }
    if (const auto *object = std::get_if<Held>(&right)) {
        return (*object)->equals(left);
    }
    return left == right;
}

std::size_t hash_of(const Value &value) {
    const std::size_t kind = std::hash<std::size_t>{}(hashed_as(value));
    return std::visit(
        [kind]<typename T>(const T &held) {
            if constexpr (std::is_same_v<T, double>) {
                return mix(kind, number_hash(held));
            } else if constexpr (std::is_same_v<T, std::string>) {
                return mix(kind, std::hash<std::string>{}(held));
            } else if constexpr (std::is_same_v<T, bool>) {
                return mix(kind, number_hash(held ? 1.0 : 0.0));
            } else if constexpr (std::is_same_v<T, Pair>) {
                return mix(mix(kind, number_hash(held.at(0))), number_hash(held.at(1)));
            } else if constexpr (std::is_same_v<T, std::shared_ptr<const Object>>) {
                return held->hash();
            } else {
                return kind;
            }
        },
        value);
}

Given given(std::string name, const Value &value) {
    Given out;
    out.name_repr = shows(text_repr(name));
    out.name = std::move(name);
    out.value.repr = shows(python_repr(value));
    out.as_given = value;
    std::visit(
        [&out]<typename T>(const T &held) {
            if constexpr (std::is_same_v<T, double>) {
                out.value.is = Given::Is::number;
                out.value.number = held;
            } else if constexpr (std::is_same_v<T, std::string>) {
                out.value.is = Given::Is::text;
                out.value.text = held;
            } else if constexpr (std::is_same_v<T, bool>) {
                out.value.is = Given::Is::boolean;
                out.value.boolean = held;
            } else if constexpr (std::is_same_v<T, Pair>) {
                out.value.is = Given::Is::sequence;
                for (const double number : held) {
                    out.items.push_back(
                        {Given::Is::number, number, false, {}, shows(float_repr(number))});
                }
            } else {
                out.value.is = Given::Is::other;
            }
        },
        value);
    return out;
}

std::string python_repr(const Value &value) {
    return std::visit(
        []<typename T>(const T &held) -> std::string {
            if constexpr (std::is_same_v<T, double>) {
                return float_repr(held);
            } else if constexpr (std::is_same_v<T, std::string>) {
                return text_repr(held);
            } else if constexpr (std::is_same_v<T, bool>) {
                return held ? "True" : "False";
            } else if constexpr (std::is_same_v<T, Pair>) {
                return std::format("({}, {})", float_repr(held.at(0)), float_repr(held.at(1)));
            } else if constexpr (std::is_same_v<T, std::shared_ptr<const Object>>) {
                return held->repr();
            } else {
                return "None";
            }
        },
        value);
}

std::string_view Aggregate::name() const {
    return spec_->name;
}

Kind Aggregate::kind() const {
    return spec_->kind;
}

bool Aggregate::numeric_only() const {
    return spec_->numeric_only;
}

std::vector<Param> Aggregate::full() const {
    std::vector<Param> out;
    out.reserve(spec_->defaults.size());
    for (const auto &each : spec_->defaults) {
        const auto set = std::ranges::find(params_, each.name, &Param::name);
        Value value = set != params_.end() ? set->value : each.value;
        if (std::holds_alternative<std::monostate>(value)) {
            throw core::UserError(std::format("sq.agg.{} needs the param {}, which was not given.",
                                              spec_->name, text_repr(each.name)),
                                  "it has no default.",
                                  std::format("give it by keyword, such as sq.agg.{}(x, {}=0.9).",
                                              spec_->name, each.name));
        }
        out.push_back({each.name, std::move(value)});
    }
    // A user's aggregate made with a param it does not take passes it on.
    for (const Param &set : params_) {
        if (std::ranges::find(spec_->defaults, set.name, &Default::name) == spec_->defaults.end()) {
            out.push_back(set);
        }
    }
    std::ranges::sort(out, {}, &Param::name);
    return out;
}

Aggregate Aggregate::user(std::string name, bool numeric_only, std::vector<Takes> takes,
                          std::vector<Param> params) {
    auto spec = std::make_shared<Spec>();
    spec->name = std::move(name);
    spec->kind = Kind::user;
    spec->numeric_only = numeric_only;
    for (auto &each : takes) {
        // The old `{**_CHECKS, **checks}`: the built-ins' checks by the
        // param's name, unless the user gave one.
        Check check = Check::none;
        if (each.own_check) {
            check = Check::own;
        } else if (each.name == "q") {
            check = Check::q;
        } else if (each.name == "method") {
            check = Check::method;
        } else if (each.name == "approx") {
            check = Check::approx;
        }
        spec->defaults.push_back({std::move(each.name), std::move(each.default_value), check});
    }
    std::ranges::sort(spec->defaults, {}, &Default::name);
    Aggregate out(std::move(spec));
    out.params_ = std::move(params);
    std::ranges::sort(out.params_, {}, &Param::name);
    return out;
}

Aggregate Aggregate::with(std::span<const Given> given, const OwnCheck &own) const {
    refuse_unknown(*spec_, given);
    Aggregate out = *this;
    for (const Given &each : given) {
        const auto &default_ = *std::ranges::find(spec_->defaults, each.name, &Default::name);
        Value normal = checked(spec_->name, default_.check, each, own);
        std::erase_if(out.params_, [&each](const Param &set) { return set.name == each.name; });
        if (!same(normal, default_.value)) {
            out.params_.push_back({each.name, std::move(normal)});
        }
    }
    std::ranges::sort(out.params_, {}, &Param::name);
    return out;
}

void Aggregate::refuse_column(const Repr &x) const {
    throw core::UserError(
        std::format("sq.agg.{} got {} where a column expression goes.", spec_->name, x()),
        "the column comes first and every param by keyword.",
        std::format("give params by keyword, such as sq.agg.{}(q=0.9), or a column, such as "
                    "sq.agg.{}(x).",
                    spec_->name, spec_->name));
}

void Aggregate::refuse_built(const Repr &returned) const {
    throw core::UserError(
        std::format("sq.agg.{}'s build returned {}, which is not a column expression.", spec_->name,
                    returned()),
        "an aggregate's build returns the expression a step learns, a duckdb.Expression.",
        R"(return one from build, such as duckdb.FunctionExpression("avg", x).)");
}

std::string Aggregate::repr() const {
    if (params_.empty()) {
        return std::format("sq.agg.{}", spec_->name);
    }
    std::string inner;
    for (const Param &each : params_) {
        inner +=
            std::format("{}{}={}", inner.empty() ? "" : ", ", each.name, python_repr(each.value));
    }
    return std::format("sq.agg.{}({})", spec_->name, inner);
}

std::size_t Aggregate::hash() const {
    std::size_t seed = std::hash<std::string>{}(spec_->name);
    for (const Param &each : params_) {
        seed = mix(mix(seed, std::hash<std::string>{}(each.name)), hash_of(each.value));
    }
    return seed;
}

bool Aggregate::operator==(const Aggregate &other) const {
    return spec_->name == other.spec_->name && params_ == other.params_;
}

const Aggregate *lookup(std::string_view name) {
    const auto &all = catalogue();
    const auto found = std::ranges::find(all, name, &Aggregate::name);
    return found != all.end() ? &*found : nullptr;
}

} // namespace sq::agg
