/// @file
/// The column selectors (ADR 0020): their kinds, their combinations' laws,
/// their `repr`s and their resolution against a schema.
#include "core/error.hpp"
#include "select/select.hpp"

#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <cstddef>
#include <cstdint>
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
                             "DECIMAL(2,1)", "DECIMAL(38,10)", "DECIMAL(18, 3)"}) {
        CHECK(sq::select::is_numeric(type));
    }
    for (const auto *type : {"VARCHAR", "BOOLEAN", "INTEGER[]", "DECIMAL(2,1)[]", "DECIMAL",
                             "DECIMAL(2)", "DECIMAL(,1)", "DECIMAL(2,1", "DATE", "integer", ""}) {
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
}

TEST_CASE("a selector combining more than max_size is refused", "[select]") {
    auto deep = Selector::numeric();
    for (std::size_t i = 1; i < Selector::max_size; ++i) {
        deep = ~deep;
    }
    CHECK(deep.size() == Selector::max_size);
    // 999 negations of numeric: its complement.
    CHECK(deep.resolve(schema()) == std::vector<std::string>{"city"});
    try {
        (void)~deep;
        FAIL("~ past max_size was not refused");
    } catch (const sq::core::UserError &e) {
        CHECK(std::string(e.message()) ==
              "The selector combines more than 1000 selectors. Why: sqlearn walks a selector "
              "to resolve and print it, and a larger one would exhaust its stack. Fix: choose "
              "the columns with fewer combinations, for example by name with sq.cols(...).");
    }
    CHECK_THROWS_AS(deep | Selector::numeric(), sq::core::UserError);
    CHECK_THROWS_AS(Selector::numeric() & deep, sq::core::UserError);
    CHECK_THROWS_AS(deep - deep, sq::core::UserError);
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
