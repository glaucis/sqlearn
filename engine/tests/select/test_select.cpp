/// @file
/// The column selectors (ADR 0020): their kinds, their combinations' laws,
/// their `repr`s and their resolution against a schema.
#include "select/select.hpp"

#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::select::Schema;
using sq::select::Selector;
using sq::select::Type;

/// Return a type by its printed name, with the id DuckDB gives it.
/// @param name The type as `str(type)` prints it.
/// @return The type.
Type ty(const std::string &name) {
    std::string id;
    if (name.ends_with("[]")) {
        id = "list";
    } else if (name == "JSON") {
        id = "varchar";
    } else {
        id = name.substr(0, name.find('('));
        for (auto &c : id) {
            if (c >= 'A' && c <= 'Z') {
                c = static_cast<char>(c - 'A' + 'a');
            }
        }
    }
    return {.name = name, .id = id};
}

/// The old tests' schema.
const Schema &schema() {
    static const Schema columns{{"id", ty("INTEGER")},
                                {"age", ty("DOUBLE")},
                                {"city", ty("VARCHAR")},
                                {"income", ty("BIGINT")}};
    return columns;
}

/// The types a generated column takes: numeric, text and neither.
const std::vector<Type> &types() {
    static const std::vector<Type> all{ty("INTEGER"),   ty("DOUBLE"),   ty("DECIMAL(2,1)"),
                                       ty("VARCHAR"),   ty("BOOLEAN"),  ty("ENUM('a', 'b')"),
                                       ty("INTEGER[]"), ty("UHUGEINT"), ty("JSON")};
    return all;
}

/// The names a generated column or cols takes, hostile ones among them.
const std::vector<std::string> &names() {
    static const std::vector<std::string> all{
        "a",  "A",  "select",           "\"q\"", "a.b",   "\xC3\x96" /* Ö */, "", "it's", "x y",
        "id", "\\", "\xC3\xB6" /* ö */, "\n",    "a\"b'c"};
    return all;
}

/// The shapes of a generated selector: three leaves, then the combinations.
enum class Shape : std::uint8_t { numeric, string, cols, either, both, except, negation };

/// How many shapes are leaves, and how many there are.
constexpr int leaves = 3;
constexpr int shapes = 7;

/// A random schema of distinct names.
rc::Gen<Schema> schemas() {
    return rc::gen::map(
        rc::gen::container<std::vector<std::pair<std::size_t, Type>>>(rc::gen::pair(
            rc::gen::inRange<std::size_t>(0, names().size()), rc::gen::elementOf(types()))),
        [](const std::vector<std::pair<std::size_t, Type>> &columns) {
            Schema out;
            std::vector<bool> seen(names().size(), false);
            for (const auto &[index, type] : columns) {
                if (!seen.at(index)) {
                    seen.at(index) = true;
                    out.emplace_back(names().at(index), type);
                }
            }
            return out;
        });
}

/// A random selector of up to `depth` combinations.
Selector selector(int depth) {
    switch (static_cast<Shape>(*rc::gen::inRange(0, depth > 0 ? shapes : leaves))) {
    case Shape::numeric:
        return Selector::numeric();
    case Shape::string:
        return Selector::string();
    case Shape::cols:
        return Selector::cols(
            *rc::gen::container<std::vector<std::string>>(rc::gen::elementOf(names())));
    case Shape::either:
        return selector(depth - 1) | selector(depth - 1);
    case Shape::both:
        return selector(depth - 1) & selector(depth - 1);
    case Shape::except:
        return selector(depth - 1) - selector(depth - 1);
    case Shape::negation:
        break;
    }
    return ~selector(depth - 1);
}

} // namespace

TEST_CASE("numeric is every integer and float width and DECIMAL", "[select]") {
    for (const auto *type : {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT",
                             "USMALLINT", "UINTEGER", "UBIGINT", "UHUGEINT", "FLOAT", "DOUBLE",
                             "DECIMAL(2,1)", "DECIMAL(38,10)", "DECIMAL(18, 3)", "DECIMAL(9,9)"}) {
        CHECK(sq::select::is_numeric(type));
    }
    // Cut short anywhere, or another word of DECIMAL's length before the
    // digits, it is no type of numbers (and never read past its end).
    for (const auto *type : {"VARCHAR", "BOOLEAN", "INTEGER[]", "DECIMAL(2,1)[]", "DECIMAL",
                             "DECIMAL(2)", "DECIMAL(,1)", "DECIMAL(2,1", "DECIMAL(2", "DECIMAL(2, ",
                             "DATE", "NOTADEC(2,1)", "integer", ""}) {
        CHECK_FALSE(sq::select::is_numeric(type));
    }
}

TEST_CASE("text is VARCHAR and any ENUM, by the type's id", "[select]") {
    CHECK(sq::select::is_text("varchar"));
    CHECK(sq::select::is_text("enum"));
    CHECK_FALSE(sq::select::is_text("VARCHAR"));
    CHECK_FALSE(sq::select::is_text("JSON"));
    CHECK_FALSE(sq::select::is_text("list"));
    CHECK_FALSE(sq::select::is_text("integer"));
    CHECK_FALSE(sq::select::is_text("struct"));
    CHECK_FALSE(sq::select::is_text(""));
}

TEST_CASE("JSON, printed JSON, is text by its id", "[select]") {
    const Schema json{{"j", ty("JSON")}, {"n", ty("INTEGER")}};
    CHECK(Selector::string().resolve(json) == std::vector<std::string>{"j"});
    CHECK(Selector::string().may_match(ty("JSON")));
    CHECK_FALSE(Selector::numeric().may_match(ty("JSON")));
}

TEST_CASE("a name in cols is found as DuckDB finds a column", "[select]") {
    const Schema columns{{"age", ty("INTEGER")}, {"City", ty("VARCHAR")}};
    // Exactly, else whatever the case, when one column matches.
    CHECK(Selector::cols({"age"}).resolve(columns) == std::vector<std::string>{"age"});
    CHECK(Selector::cols({"AGE", "city"}).resolve(columns) ==
          std::vector<std::string>{"age", "City"});
    CHECK(Selector::cols({"AGE"}).unmatched(columns).empty());
    // A name matching nothing is left out of resolve and listed unmatched.
    CHECK(Selector::cols({"gone", "age"}).resolve(columns) == std::vector<std::string>{"age"});
    CHECK(Selector::cols({"gone", "age"}).unmatched(columns) == std::vector<std::string>{"gone"});
    // Every ASCII letter is matched without its case, Z included.
    const Schema letters{{"az", ty("INTEGER")}};
    CHECK(Selector::cols({"AZ"}).resolve(letters) == std::vector<std::string>{"az"});
    // Exact beats case: `a` and `A` both present, each name finds its own.
    const Schema both{{"a", ty("INTEGER")}, {"A", ty("INTEGER")}};
    CHECK(Selector::cols({"A"}).resolve(both) == std::vector<std::string>{"A"});
    // Two columns match by case alone, neither exactly: ambiguous, so chosen
    // by no one (it is refused apart, as ambiguous, not as unmatched).
    const Schema twins{{"aB", ty("INTEGER")}, {"Ab", ty("INTEGER")}};
    CHECK(Selector::cols({"AB"}).resolve(twins).empty());
    CHECK(Selector::cols({"AB"}).unmatched(twins).empty());
    CHECK(Selector::cols({"AB"}).ambiguous(twins).size() == 1);
    // Other rules list nothing unmatched.
    CHECK(Selector::numeric().unmatched(columns).empty());
}

TEST_CASE("every name written in a rule must match a column, but one only taken away", "[select]") {
    const Schema columns{{"age", ty("INTEGER")}, {"City", ty("VARCHAR")}};
    const auto gone = Selector::cols({"gone"});
    const auto names = std::vector<std::string>{"gone"};
    CHECK((gone | Selector::numeric()).unmatched(columns) == names);
    CHECK((Selector::numeric() | gone).unmatched(columns) == names);
    CHECK((gone & Selector::numeric()).unmatched(columns) == names);
    CHECK((~~gone).unmatched(columns) == names);
    CHECK((Selector::numeric() - (Selector::numeric() - gone)).unmatched(columns) == names);
    CHECK((gone - Selector::numeric()).unmatched(columns) == names);
    // ASSUMPTION: a name only excluded with `-` and absent changes nothing, so
    // it is not listed (a ruling for ADR 0103).
    CHECK((Selector::numeric() - gone).unmatched(columns).empty());
    // ASSUMPTION: the same under `~`: `~cols("gone")` on data without `gone`
    // selects everything, as before (a ruling for ADR 0103).
    CHECK((~gone).unmatched(columns).empty());
    CHECK((Selector::numeric() & ~gone).unmatched(columns).empty());
    // A shared node is walked once: `s | s`, doubled, lists its name once.
    constexpr int doublings = 40;
    auto doubled = gone;
    for (int times = 0; times < doublings; ++times) {
        doubled = doubled | doubled;
    }
    CHECK(doubled.unmatched(columns) == names);
    // Type rules write no name.
    CHECK((Selector::numeric() | Selector::string()).unmatched(columns).empty());
}

TEST_CASE("a name matching two columns by case alone is ambiguous", "[select]") {
    const Schema twins{{"age", ty("INTEGER")}, {"Age", ty("INTEGER")}};
    const auto found = Selector::cols({"AGE"}).ambiguous(twins);
    REQUIRE(found.size() == 1);
    CHECK(found.front().first == "AGE");
    CHECK(found.front().second == std::vector<std::string>{"age", "Age"});
    CHECK(Selector::cols({"AGE"}).unmatched(twins).empty());
    CHECK(Selector::cols({"AGE"}).resolve(twins).empty());
    // Exactly named, it is not ambiguous.
    CHECK(Selector::cols({"Age"}).ambiguous(twins).empty());
    CHECK((Selector::numeric() | Selector::cols({"AGE"})).ambiguous(twins).size() == 1);
}

TEST_CASE("selectors resolve in schema order", "[select]") {
    const auto numeric = Selector::numeric();
    const auto text = Selector::string();
    CHECK((numeric - Selector::cols({"id"})).resolve(schema()) ==
          std::vector<std::string>{"age", "income"});
    CHECK((text | Selector::cols({"id"})).resolve(schema()) ==
          std::vector<std::string>{"id", "city"});
    CHECK((~numeric).resolve(schema()) == std::vector<std::string>{"city"});
    CHECK((numeric & Selector::cols({"city", "age"})).resolve(schema()) ==
          std::vector<std::string>{"age"});
    CHECK(Selector::cols({"income", "id"}).resolve(schema()) ==
          std::vector<std::string>{"id", "income"});
}

TEST_CASE("a name absent from the schema is left out", "[select]") {
    CHECK(Selector::cols({"nope", "age"}).resolve(schema()) == std::vector<std::string>{"age"});
    CHECK(Selector::cols({"nope"}).resolve(schema()).empty());
    CHECK(Selector::cols({}).resolve(schema()).empty());
}

TEST_CASE("a selector of names alone lists its names", "[select]") {
    CHECK(Selector::cols({"income", "id"}).names() == std::vector<std::string>{"income", "id"});
    CHECK(Selector::cols({}).names() == std::vector<std::string>{});
    // Any other rule lists none: what it chooses is not a list of names.
    CHECK_FALSE(Selector::numeric().names().has_value());
    CHECK_FALSE((Selector::cols({"a"}) | Selector::cols({"b"})).names().has_value());
    CHECK_FALSE((~Selector::cols({"a"})).names().has_value());
}

TEST_CASE("a name chooses its exact column, hostile or equal without case", "[select]") {
    Schema hostile;
    for (const auto *name : {"select", "\"q\"", "a.b", "\xC3\x96", "\xC3\xB6", "a", "A"}) {
        hostile.emplace_back(name, ty("INTEGER"));
    }
    for (const auto &[name, type] : hostile) {
        CHECK(Selector::cols({name}).resolve(hostile) == std::vector<std::string>{name});
    }
}

TEST_CASE("may_match is sound through every combination", "[select]") {
    const auto num = Selector::numeric();
    const auto text = Selector::string();
    const auto name = Selector::cols({"id"});
    CHECK(num.may_match(ty("INTEGER")));
    CHECK_FALSE(text.may_match(ty("INTEGER")));
    CHECK(text.may_match(ty("VARCHAR")));
    CHECK((~num).may_match(ty("VARCHAR")));
    CHECK_FALSE((~num).may_match(ty("DOUBLE")));
    CHECK(Selector::cols({"a"}).may_match(ty("INTEGER")));
    CHECK((num - name).may_match(ty("INTEGER")));
    CHECK_FALSE((num & text).may_match(ty("INTEGER")));
    CHECK((num | text).may_match(ty("VARCHAR")));
    CHECK_FALSE((~(num | text)).may_match(ty("VARCHAR")));
    CHECK_FALSE((~(num & ~text)).may_match(ty("INTEGER")));
    CHECK((~(num & text)).may_match(ty("INTEGER")));
    CHECK_FALSE((num - ~text).may_match(ty("INTEGER")));
    CHECK_FALSE((~(num - text)).may_match(ty("INTEGER")));
    CHECK((~(num - name)).may_match(ty("INTEGER")));
    CHECK_FALSE((num - num).may_match(ty("INTEGER")));
    CHECK((~~num).may_match(ty("INTEGER")));
    CHECK((~(name & num)).may_match(ty("INTEGER")));
    // Two names together choose some columns of a type, never all of them.
    CHECK((~(Selector::cols({"a"}) | name)).may_match(ty("INTEGER")));
}

TEST_CASE("selectors print as the old Python's", "[select]") {
    const auto num = Selector::numeric();
    const auto text = Selector::string();
    CHECK(Selector::cols({"a", "b"}).repr() == "cols('a', 'b')");
    CHECK(Selector::cols({}).repr() == "cols()");
    CHECK(num.repr() == "numeric()");
    CHECK(text.repr() == "string()");
    CHECK((num - Selector::cols({"id"})).repr() == "(numeric() - cols('id'))");
    CHECK((~text | num).repr() == "((~string()) | numeric())");
    CHECK((num & text).repr() == "(numeric() & string())");
    CHECK(Selector::cols({"x y"}).repr() == "cols('x y')");
    CHECK(Selector::cols({"it's", "a\"b'c", "\\\t\n\r\x01\x7f"}).repr() ==
          R"(cols("it's", 'a"b\'c', '\\\t\n\r\x01\x7f'))");
    CHECK(Selector::cols({"x"}).repr(
              [](std::string_view name) { return "<" + std::string(name) + ">"; }) == "cols(<x>)");
}

TEST_CASE("selectors compare and hash by their rule", "[select]") {
    CHECK(Selector::numeric() == Selector::numeric());
    CHECK_FALSE(Selector::numeric() == Selector::string());
    CHECK(Selector::numeric() - Selector::cols({"id"}) ==
          Selector::numeric() - Selector::cols({"id"}));
    CHECK_FALSE(Selector::numeric() - Selector::cols({"id"}) ==
                (Selector::numeric() & Selector::cols({"id"})));
    CHECK_FALSE(Selector::cols({"a", "b"}) == Selector::cols({"b", "a"}));
    CHECK(Selector::cols({"a"}).hash() == Selector::cols({"a"}).hash());
    // Rules that differ by their kind, a name or a side hash apart, so a set
    // of selectors keeps them in buckets of their own.
    const auto id = Selector::cols({"id"});
    const std::vector<Selector> distinct{Selector::numeric(),
                                         Selector::string(),
                                         Selector::cols({"a"}),
                                         Selector::cols({"b"}),
                                         Selector::numeric() - id,
                                         Selector::string() - id,
                                         Selector::numeric() - Selector::cols({"x"}),
                                         id - Selector::numeric(),
                                         ~Selector::numeric()};
    for (std::size_t i = 0; i < distinct.size(); ++i) {
        for (std::size_t j = i + 1; j < distinct.size(); ++j) {
            CHECK(distinct.at(i).hash() != distinct.at(j).hash());
        }
    }
}

TEST_CASE("a selector of any depth resolves, plans, compares, prints and is freed", "[select]") {
    constexpr int depth = 100'000;
    const auto chain = [] {
        auto out = Selector::numeric();
        for (int i = 0; i < depth; ++i) {
            out = out | Selector::cols({"city"});
        }
        return out;
    };
    const auto deep = chain();
    CHECK(deep.resolve(schema()) == std::vector<std::string>{"id", "age", "city", "income"});
    CHECK(deep.may_match(ty("BOOLEAN")));
    CHECK_FALSE((deep - Selector::cols({"x"}) & Selector::string()).may_match(ty("BOOLEAN")));
    const auto again = chain();
    CHECK(deep == again);
    CHECK(deep.hash() == again.hash());
    CHECK_FALSE(deep == (again | Selector::numeric()));
    const auto text = deep.repr();
    CHECK(text.starts_with(std::string(depth, '(') + "numeric() | cols('city'))"));
    CHECK(text.ends_with(" | cols('city'))"));

    auto negated = Selector::numeric();
    for (int i = 0; i <= depth; ++i) {
        negated = ~negated;
    }
    // An odd number of negations of numeric: its complement.
    CHECK(negated.resolve(schema()) == std::vector<std::string>{"city"});
    CHECK_FALSE(negated.may_match(ty("INTEGER")));
}

TEST_CASE("a selector doubled 30 times shares its nodes and stays fast", "[select]") {
    constexpr int doublings = 30;
    const auto doubled = [] {
        auto out = Selector::numeric() - Selector::cols({"id"});
        for (int i = 0; i < doublings; ++i) {
            out = out | out;
        }
        return out;
    };
    const auto s = doubled();
    CHECK(s.resolve(schema()) == std::vector<std::string>{"age", "income"});
    CHECK(s.may_match(ty("INTEGER")));
    CHECK_FALSE(s.may_match(ty("VARCHAR")));
    const auto t = doubled();
    CHECK(s == t);
    CHECK(s.hash() == t.hash());
    CHECK_FALSE(s == (t & t));
    CHECK((~s).resolve(schema()) == std::vector<std::string>{"id", "city"});
}

TEST_CASE("the combinations' laws hold on random schemas", "[select]") {
    rc::prop("~~s resolves as s", [] {
        const auto schema_ = *schemas();
        const auto s = selector(3);
        RC_ASSERT((~~s).resolve(schema_) == s.resolve(schema_));
    });
    rc::prop("De Morgan's laws", [] {
        const auto schema_ = *schemas();
        const auto a = selector(2);
        const auto b = selector(2);
        RC_ASSERT((~(a | b)).resolve(schema_) == (~a & ~b).resolve(schema_));
        RC_ASSERT((~(a & b)).resolve(schema_) == (~a | ~b).resolve(schema_));
    });
    rc::prop("a - b resolves as a & ~b", [] {
        const auto schema_ = *schemas();
        const auto a = selector(2);
        const auto b = selector(2);
        RC_ASSERT((a - b).resolve(schema_) == (a & ~b).resolve(schema_));
    });
    rc::prop("resolve keeps schema order and chooses a subset", [] {
        const auto schema_ = *schemas();
        const auto chosen = selector(3).resolve(schema_);
        std::size_t at = 0;
        for (const auto &name : chosen) {
            while (at < schema_.size() && schema_.at(at).first != name) {
                ++at;
            }
            RC_ASSERT(at < schema_.size());
            ++at;
        }
    });
    rc::prop("may_match is false only when no column of the type is chosen", [] {
        const auto schema_ = *schemas();
        const auto s = selector(3);
        const auto chosen = s.resolve(schema_);
        for (const auto &[name, type] : schema_) {
            if (!s.may_match(type)) {
                RC_ASSERT(std::find(chosen.begin(), chosen.end(), name) == chosen.end());
            }
        }
    });
    rc::prop("equal selectors print and hash alike", [] {
        const auto s = selector(3);
        const auto copy = s; // NOLINT(performance-unnecessary-copy-initialization)
        RC_ASSERT(copy == s);
        RC_ASSERT(copy.repr() == s.repr());
        RC_ASSERT(copy.hash() == s.hash());
    });
}
