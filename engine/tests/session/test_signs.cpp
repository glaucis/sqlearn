/// @file
/// The memory of signs: an equal sign recalls the key remembered with it,
/// nothing else recalls anything, and it holds at most 4096 sources.
#include "session/signs.hpp"

#include "session/session.hpp"

#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <cstddef>
#include <cstdint>
#include <optional>
#include <set>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

namespace {

using sq::session::ContentKey;
using sq::session::Sign;
using sq::session::SignBypass;
using sq::session::SignMemory;
using sq::session::signs;

constexpr std::uint64_t kAnswer = 42;
constexpr std::uint64_t kNewest = 9999;
constexpr std::uint64_t kFive = 5;

/// Whether `got` holds `want`, field by field.
bool same(const std::optional<ContentKey> &got, const ContentKey &want) {
    return got.has_value() && got->rows == want.rows && got->hash == want.hash &&
           got->schema == want.schema;
}

ContentKey key_of(std::uint64_t hash) {
    return ContentKey{.rows = 3, .hash = hash, .schema = {{"x", "INTEGER"}}};
}

/// The hash of a recalled key, so a missing key fails an assertion.
std::optional<std::uint64_t> hash_of(const std::optional<ContentKey> &key) {
    return key ? std::optional{key->hash} : std::nullopt;
}

Sign sign_of(std::vector<std::string> parts) {
    return Sign{.parts = std::move(parts)};
}

} // namespace

TEST_CASE("an equal sign recalls the remembered key") {
    SignMemory memory;
    memory.remember("t", sign_of({"db:1:2:7", "setting:a=b"}), key_of(kAnswer));
    CHECK(same(memory.recall("t", sign_of({"db:1:2:7", "setting:a=b"})), key_of(kAnswer)));
}

TEST_CASE("any differing part forgets nothing and recalls nothing") {
    SignMemory memory;
    memory.remember("t", sign_of({"db:1:2:7", "setting:a=b"}), key_of(kAnswer));
    CHECK_FALSE(memory.recall("t", sign_of({"db:1:2:8", "setting:a=b"})).has_value());
    CHECK_FALSE(memory.recall("t", sign_of({"db:1:2:7"})).has_value());
    CHECK_FALSE(memory.recall("t", sign_of({"db:1:2:7", "setting:a=b", "x"})).has_value());
    CHECK_FALSE(memory.recall("other", sign_of({"db:1:2:7", "setting:a=b"})).has_value());
    CHECK(memory.size() == 1);
    // The entry is still there for its own sign.
    CHECK(hash_of(memory.recall("t", sign_of({"db:1:2:7", "setting:a=b"}))) == kAnswer);
}

TEST_CASE("a source remembered again replaces its entry") {
    SignMemory memory;
    memory.remember("t", sign_of({"a"}), key_of(1));
    memory.remember("t", sign_of({"b"}), key_of(2));
    CHECK(memory.size() == 1);
    CHECK_FALSE(memory.recall("t", sign_of({"a"})).has_value());
    CHECK(hash_of(memory.recall("t", sign_of({"b"}))) == 2);
}

TEST_CASE("the 4097th source forgets the least recently used") {
    SignMemory memory;
    for (std::size_t i = 0; i < SignMemory::kBound; ++i) {
        memory.remember("s" + std::to_string(i), sign_of({"a"}), key_of(i));
    }
    CHECK(memory.size() == SignMemory::kBound);
    // Using s0 makes s1 the least recently used.
    REQUIRE(memory.recall("s0", sign_of({"a"})).has_value());
    memory.remember("new", sign_of({"a"}), key_of(kNewest));
    CHECK(memory.size() == SignMemory::kBound);
    CHECK_FALSE(memory.recall("s1", sign_of({"a"})).has_value());
    CHECK(memory.recall("s0", sign_of({"a"})).has_value());
    CHECK(memory.recall("s2", sign_of({"a"})).has_value());
    CHECK(hash_of(memory.recall("new", sign_of({"a"}))) == kNewest);
}

TEST_CASE("forget_all empties it") {
    SignMemory memory;
    memory.remember("a", sign_of({"x"}), key_of(1));
    memory.remember("b", sign_of({"x"}), key_of(2));
    memory.forget_all();
    CHECK(memory.size() == 0);
    CHECK_FALSE(memory.recall("a", sign_of({"x"})).has_value());
}

TEST_CASE("under a bypass the memory neither recalls nor remembers, and keeps its entries") {
    SignMemory memory;
    memory.remember("t", sign_of({"a"}), key_of(1));
    {
        const SignBypass bypass;
        CHECK_FALSE(memory.recall("t", sign_of({"a"})).has_value());
        memory.remember("u", sign_of({"a"}), key_of(2));
        memory.remember("t", sign_of({"b"}), key_of(3));
        CHECK(memory.size() == 1);
        {
            const SignBypass inner;
        }
        // An inner guard's end does not end the outer one.
        CHECK_FALSE(memory.recall("t", sign_of({"a"})).has_value());
    }
    CHECK(memory.size() == 1);
    CHECK(hash_of(memory.recall("t", sign_of({"a"}))) == 1);
}

TEST_CASE("the process's memory is one") {
    signs().forget_all();
    signs().remember("p", sign_of({"a"}), key_of(kFive));
    CHECK(&signs() == &signs());
    CHECK(hash_of(signs().recall("p", sign_of({"a"}))) == kFive);
    signs().forget_all();
}

TEST_CASE("the memory never recalls a key for a sign it was not given with") {
    rc::prop("a recalled key was remembered with that source and sign", [] {
        struct Op {
            bool remember;
            int source;
            int sign;
        };
        const auto ops = *rc::gen::container<std::vector<Op>>(
            rc::gen::build<Op>(rc::gen::set(&Op::remember, rc::gen::arbitrary<bool>()),
                               rc::gen::set(&Op::source, rc::gen::inRange(0, 3)),
                               rc::gen::set(&Op::sign, rc::gen::inRange(0, 3))));
        SignMemory memory;
        std::set<std::tuple<int, int, std::uint64_t>> given;
        std::uint64_t next = 0;
        for (const auto &op : ops) {
            const std::string source = "s" + std::to_string(op.source);
            const Sign sign = sign_of({"p" + std::to_string(op.sign)});
            if (op.remember) {
                memory.remember(source, sign, key_of(next));
                given.emplace(op.source, op.sign, next);
                ++next;
            } else if (const auto got = memory.recall(source, sign)) {
                RC_ASSERT(given.contains({op.source, op.sign, got->hash}));
            }
        }
    });
}
