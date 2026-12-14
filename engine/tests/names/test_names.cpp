/// @file
/// The naming rule of created columns (ADR 0035), and the lowercase it
/// compares names by, Python's `str.lower()`.
#include "names/names.hpp"

#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <cstddef>
// std::initializer_list, cat's argument: misc-include-cleaner counts it
// used, include-what-you-use takes it from <set>.
#include <initializer_list> // IWYU pragma: keep
#include <set>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::names::lower;
using sq::names::name_columns;
using sq::names::Planned;

std::vector<std::string> named(const std::vector<Planned> &planned,
                               const std::vector<std::string> &taken = {}) {
    return name_columns(planned, taken);
}

/// A few pieces of a name, some equal to others without case, some not
/// ASCII, so a generated name clashes often.
rc::Gen<std::string> piece() {
    static const std::vector<std::string> pieces{"a",
                                                 "A",
                                                 "o",
                                                 "O",
                                                 "_",
                                                 "2",
                                                 "3",
                                                 "\xC3\x96" /* Ö */,
                                                 "\xC3\xB6" /* ö */,
                                                 "\xCE\xA3" /* Σ */,
                                                 "\xCF\x82" /* ς */,
                                                 "\xCF\x83" /* σ */,
                                                 "\xC4\xB0" /* İ */,
                                                 "i"};
    return rc::gen::map(rc::gen::container<std::vector<std::string>>(rc::gen::elementOf(pieces)),
                        [](const std::vector<std::string> &parts) {
                            std::string out;
                            for (const auto &part : parts) {
                                out += part;
                            }
                            return out;
                        });
}

/// Return the pieces joined.
std::string cat(std::initializer_list<std::string_view> parts) {
    std::string out;
    for (const auto part : parts) {
        out += part;
    }
    return out;
}

std::string wanted(const Planned &p) {
    return p.label.empty() ? p.column : p.column + "_" + p.label;
}

} // namespace

TEST_CASE("a label follows its column, the empty label is the column", "[names]") {
    CHECK(named({{"city", "Oslo"}, {"age", ""}}) == std::vector<std::string>{"city_Oslo", "age"});
}

TEST_CASE("names that clash without case are numbered in sorted order of label", "[names]") {
    CHECK(named({{"city", "oslo"}, {"city", "Oslo"}, {"city", "NULL"}}) ==
          std::vector<std::string>{"city_oslo_2", "city_Oslo", "city_NULL"});
}

TEST_CASE("an input column is never renamed", "[names]") {
    CHECK(named({{"city", "Oslo"}}, {"city_oslo"}) == std::vector<std::string>{"city_Oslo_2"});
}

TEST_CASE("a number in use is skipped", "[names]") {
    CHECK(named({{"a", "x"}, {"a", "X"}}, {"a_x_2"}) == std::vector<std::string>{"a_x_3", "a_X"});
}

TEST_CASE("equal labels keep their planned order", "[names]") {
    CHECK(named({{"c", "NULL"}, {"c", "NULL"}}) == std::vector<std::string>{"c_NULL", "c_NULL_2"});
}

TEST_CASE("the column itself keeps its name", "[names]") {
    CHECK(named({{"a", "b"}, {"a_b", ""}}) == std::vector<std::string>{"a_b_2", "a_b"});
}

TEST_CASE("sorted order of label is code-point order, not ASCII's alone", "[names]") {
    // KELVIN SIGN U+212A lowers to k: after K and k in code-point order.
    CHECK(named({{"c", "\xE2\x84\xAA"}, {"c", "k"}, {"c", "K"}}) ==
          std::vector<std::string>{"c_\xE2\x84\xAA_3", "c_k_2", "c_K"});
    // Ö (U+00D6) before ö (U+00F6); DuckDB would not clash them, Python's
    // lower does.
    CHECK(named({{"c", "\xC3\xB6"}, {"c", "\xC3\x96"}}) ==
          std::vector<std::string>{"c_\xC3\xB6_2", "c_\xC3\x96"});
}

TEST_CASE("no planned output gives no name", "[names]") {
    CHECK(named({}, {"a"}).empty());
}

TEST_CASE("lower is Python's str.lower on ASCII and Latin", "[names]") {
    CHECK(lower("City_OSLO 2") == "city_oslo 2");
    CHECK(lower("\xC3\x96") == "\xC3\xB6");                 // Ö → ö
    CHECK(lower("\xC3\x9F") == "\xC3\x9F");                 // ß stays ß
    CHECK(lower("\xE1\xBA\x9E") == "\xC3\x9F");             // ẞ → ß
    CHECK(lower("\xF0\x90\x90\x80") == "\xF0\x90\x90\xA8"); // 𐐀 → 𐐨
    CHECK(lower("").empty());
}

TEST_CASE("lower gives Python's full mapping of dotted capital I, two code points", "[names]") {
    CHECK(lower("\xC4\xB0") == "i\xCC\x87"); // İ → i + COMBINING DOT ABOVE
}

TEST_CASE("lower gives capital sigma its final form by Python's rule", "[names]") {
    const std::string alpha = "\xCE\x91";        // Α
    const std::string sigma = "\xCE\xA3";        // Σ
    const std::string small_alpha = "\xCE\xB1";  // α
    const std::string final_sigma = "\xCF\x82";  // ς
    const std::string medial_sigma = "\xCF\x83"; // σ
    CHECK(lower(sigma) == medial_sigma);
    CHECK(lower(cat({alpha, sigma})) == cat({small_alpha, final_sigma}));
    CHECK(lower(cat({alpha, sigma, alpha})) == cat({small_alpha, medial_sigma, small_alpha}));
    CHECK(lower(cat({alpha, sigma, "."})) == cat({small_alpha, final_sigma, "."}));
    CHECK(lower(cat({alpha, "'", sigma})) == cat({small_alpha, "'", final_sigma}));
    CHECK(lower(cat({sigma, sigma})) == cat({medial_sigma, final_sigma}));
    CHECK(lower(cat({"_", sigma})) == cat({"_", medial_sigma}));
}

TEST_CASE("lower passes bytes that are not UTF-8 through unchanged", "[names]") {
    CHECK(lower("A\xFF-B") == "a\xFF-b");
    CHECK(lower("\xC3") == "\xC3");                         // cut short
    CHECK(lower("\xC0\x81") == "\xC0\x81");                 // overlong
    CHECK(lower("\xED\xA0\x80Z") == "\xED\xA0\x80z");       // a surrogate
    CHECK(lower("\xF4\x90\x80\x80") == "\xF4\x90\x80\x80"); // past U+10FFFF
    CHECK(lower(std::string("A\0B", 3)) == std::string("a\0b", 3));
}

TEST_CASE("the names are pairwise distinct without case, none taken", "[names]") {
    rc::prop("name_columns gives distinct names, none in taken", [] {
        const auto columns =
            *rc::gen::nonEmpty(rc::gen::container<std::vector<std::string>>(piece()));
        const auto count = *rc::gen::inRange<std::size_t>(0, 12);
        std::vector<Planned> planned;
        planned.reserve(count);
        for (std::size_t i = 0; i < count; ++i) {
            planned.push_back({*rc::gen::elementOf(columns), *piece()});
        }
        const auto taken = *rc::gen::container<std::vector<std::string>>(piece());
        const auto names = name_columns(planned, taken);
        RC_ASSERT(names.size() == planned.size());
        std::set<std::string> seen;
        for (const auto &name : taken) {
            seen.insert(lower(name));
        }
        for (std::size_t i = 0; i < names.size(); ++i) {
            RC_ASSERT(seen.insert(lower(names.at(i))).second);
            RC_ASSERT(names.at(i).starts_with(wanted(planned.at(i))));
        }
    });
}
