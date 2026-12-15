/// @file
/// The naming rule (ADR 0035), as the old Python's `name_columns` to the
/// letter, and Python 3.12's `str.lower()` from the generated table
/// lower_table.inc (make_lower_table.py, run by hand).
#include "names/names.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <functional>
#include <iterator>
#include <numeric>
#include <span>
#include <string>
#include <string_view>
#include <unordered_set>
#include <utility>
#include <vector>

namespace sq::names {

namespace {

/// One code point whose lowercase differs from itself: one code point, or
/// two (`second` is 0 when one).
struct Lowercase {
    char32_t from;
    char32_t first;
    char32_t second;
};

/// A run of code points, first and last included.
struct Run {
    char32_t first;
    char32_t last;
};

// lowercase_table, case_ignorable_runs and cased_runs.
#include "lower_table.inc"

/// Capital sigma, the one code point whose lowercase depends on its context,
/// and its final form.
constexpr char32_t capital_sigma = U'Σ';
constexpr char32_t final_sigma = U'ς';

/// The bytes below this are ASCII, one byte a code point.
constexpr unsigned ascii_end = 0x80U;
/// A continuation byte is 10xxxxxx: its mark, and the six bits it carries.
constexpr unsigned continuation_mark = 0x80U;
constexpr unsigned continuation_bits = 6U;
constexpr unsigned continuation_mask = 0x3FU;
/// The bounds of any continuation byte but a sequence's second.
constexpr unsigned continuation_low = 0x80U;
constexpr unsigned continuation_high = 0xBFU;

/// The lead bytes of well-formed sequences of two to four bytes, and the
/// bounds of the byte after each, which bar overlong forms, surrogates and
/// code points past U+10FFFF: the Unicode Standard's Table 3-7.
struct Lead {
    unsigned first;
    unsigned last;
    std::size_t size;
    unsigned payload_mask;
    unsigned second_low;
    unsigned second_high;
};

// first, last, size, payload_mask, second_low, second_high
constexpr std::array<Lead, 8> leads{{
    {0xC2U, 0xDFU, 2, 0x1FU, 0x80U, 0xBFU},
    {0xE0U, 0xE0U, 3, 0x0FU, 0xA0U, 0xBFU},
    {0xE1U, 0xECU, 3, 0x0FU, 0x80U, 0xBFU},
    {0xEDU, 0xEDU, 3, 0x0FU, 0x80U, 0x9FU},
    {0xEEU, 0xEFU, 3, 0x0FU, 0x80U, 0xBFU},
    {0xF0U, 0xF0U, 4, 0x07U, 0x90U, 0xBFU},
    {0xF1U, 0xF3U, 4, 0x07U, 0x80U, 0xBFU},
    {0xF4U, 0xF4U, 4, 0x07U, 0x80U, 0x8FU},
}};

/// The first code point that needs two, three and four bytes, and the lead
/// byte's mark of a sequence of one to four bytes.
constexpr std::array<char32_t, 3> size_starts{0x80U, 0x800U, 0x10000U};
constexpr std::array<unsigned, 4> lead_marks{0x00U, 0xC0U, 0xE0U, 0xF0U};

/// One unit of a text: a code point well formed in UTF-8, or one byte that
/// begins none.
struct Unit {
    char32_t code_point;
    std::size_t size;
    bool valid;
};

/// Read the unit at the front of `rest`, which is not empty.
Unit read_unit(std::string_view rest) {
    const auto byte = [&](std::size_t i) { return static_cast<unsigned char>(rest.at(i)); };
    const unsigned lead = byte(0);
    if (lead < ascii_end) {
        return {.code_point = lead, .size = 1, .valid = true};
    }
    const Unit invalid{.code_point = lead, .size = 1, .valid = false};
    const auto found = std::ranges::find_if(
        leads, [&](const Lead &l) { return lead >= l.first && lead <= l.last; });
    if (found == leads.end() || rest.size() < found->size) {
        return invalid;
    }
    char32_t code_point = lead & found->payload_mask;
    for (std::size_t i = 1; i < found->size; ++i) {
        const unsigned next = byte(i);
        const unsigned low = i == 1 ? found->second_low : continuation_low;
        const unsigned high = i == 1 ? found->second_high : continuation_high;
        if (next < low || next > high) {
            return invalid;
        }
        code_point = (code_point << continuation_bits) | (next & continuation_mask);
    }
    return {.code_point = code_point, .size = found->size, .valid = true};
}

/// Return a code point, at most U+10FFFF, in UTF-8.
std::string utf8_of(char32_t code_point) {
    std::string out;
    const auto size = static_cast<std::size_t>(std::ranges::count_if(
                          size_starts, [&](char32_t start) { return code_point >= start; })) +
                      1;
    const auto shifted = [&](std::size_t continuations) {
        return static_cast<unsigned>(code_point >> (continuation_bits * continuations));
    };
    out.push_back(static_cast<char>(lead_marks.at(size - 1) | shifted(size - 1)));
    for (std::size_t left = size - 1; left > 0; --left) {
        out.push_back(
            static_cast<char>(continuation_mark | (shifted(left - 1) & continuation_mask)));
    }
    return out;
}

/// Return whether a code point lies in one of `runs`, sorted and apart.
template <std::size_t N> bool in_runs(const std::array<Run, N> &runs, char32_t code_point) {
    const auto it = std::ranges::upper_bound(runs, code_point, std::less{}, &Run::first);
    return it != runs.begin() && std::prev(it)->last >= code_point;
}

bool case_ignorable(const Unit &unit) {
    return unit.valid && in_runs(case_ignorable_runs, unit.code_point);
}

bool cased(const Unit &unit) {
    return unit.valid && in_runs(cased_runs, unit.code_point);
}

/// Return whether the text `after`, which follows a capital sigma, leaves
/// Final_Sigma's context standing: the first unit that is not case-ignorable,
/// if any, is not cased. Reads units as it goes, so a long text costs no
/// memory, and each case-ignorable stretch is read by the one sigma before it.
bool no_cased_follows(std::string_view after) {
    while (!after.empty()) {
        const Unit unit = read_unit(after);
        if (!case_ignorable(unit)) {
            return !cased(unit);
        }
        after.remove_prefix(unit.size);
    }
    return true;
}

/// Return the lowercase of one well-formed code point.
std::string lower_of(char32_t code_point) {
    const auto it =
        std::ranges::lower_bound(lowercase_table, code_point, std::less{}, &Lowercase::from);
    if (it == lowercase_table.end() || it->from != code_point) {
        return utf8_of(code_point);
    }
    std::string out = utf8_of(it->first);
    if (it->second != 0) {
        out += utf8_of(it->second);
    }
    return out;
}

/// Return `<head>_<tail>`, or `<head>` for the tail `""`: a column and its
/// label, or a name and its number.
std::string joined(std::string_view head, std::string_view tail) {
    std::string out(head);
    if (!tail.empty()) {
        out += '_';
        out += tail;
    }
    return out;
}

} // namespace

std::string lower(std::string_view utf8) {
    std::string out;
    out.reserve(utf8.size());
    // Whether the first unit before the next one that is not case-ignorable
    // is cased, which Final_Sigma's context reads.
    bool cased_before = false;
    for (std::string_view rest = utf8; !rest.empty();) {
        const Unit unit = read_unit(rest);
        rest.remove_prefix(unit.size);
        if (!unit.valid) {
            out.push_back(static_cast<char>(unit.code_point));
        } else if (unit.code_point == capital_sigma && cased_before && no_cased_follows(rest)) {
            out += utf8_of(final_sigma);
        } else {
            out += lower_of(unit.code_point);
        }
        if (!case_ignorable(unit)) {
            cased_before = cased(unit);
        }
    }
    return out;
}

std::vector<std::string> name_columns(std::span<const Planned> planned,
                                      std::span<const std::string> taken) {
    std::vector<std::string> wanted;
    std::vector<std::string_view> labels;
    wanted.reserve(planned.size());
    labels.reserve(planned.size());
    for (const Planned &p : planned) {
        wanted.push_back(joined(p.column, p.label));
        labels.push_back(p.label);
    }
    std::unordered_set<std::string> used;
    for (const std::string &name : taken) {
        used.insert(lower(name));
    }
    // Sorted order of label: std::string's order, which compares bytes as
    // unsigned char, is code-point order on UTF-8, as Python's on str.
    std::vector<std::size_t> order(planned.size());
    std::iota(order.begin(), order.end(), std::size_t{0});
    std::ranges::stable_sort(order, std::less{}, [&](std::size_t i) { return labels.at(i); });
    std::vector<std::string> names(planned.size());
    std::vector<std::size_t> clashing;
    for (const std::size_t i : order) {
        if (used.insert(lower(wanted.at(i))).second) {
            names.at(i) = wanted.at(i);
        } else {
            clashing.push_back(i);
        }
    }
    for (const std::size_t i : clashing) {
        std::size_t number = 2;
        while (used.contains(lower(joined(wanted.at(i), std::to_string(number))))) {
            ++number;
        }
        names.at(i) = joined(wanted.at(i), std::to_string(number));
        used.insert(lower(names.at(i)));
    }
    return names;
}

} // namespace sq::names
