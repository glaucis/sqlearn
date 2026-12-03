/// @file
/// The raw group's views of memory another library owns: spans over its
/// pointers, and one aggregate state's layout in its memory.
#include "core/error.hpp"
#include "raw/borrowed.hpp"
#include "raw/buffer.hpp"

#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <span>

namespace {

using sq::core::PreconditionError;
/// An owner the doubles came from, as DuckDB's allocator is in the extension.
struct Owner {};

/// A state whose doubles an Owner gave.
using State = sq::raw::StateMemory<Owner>;

/// The boundary a state's memory and borrowed doubles start on.
constexpr std::size_t boundary = alignof(double);

/// Bytes another library would give, on an 8-byte boundary.
/// @tparam N How many.
template <std::size_t N> struct Bytes {
    alignas(boundary) std::array<unsigned char, N> bytes{};
};

/// A value written through one view and read through another.
constexpr double written = 2.5;

/// What a state's count is set to.
constexpr std::uint64_t rows = 7;

/// A block's doubles.
constexpr std::size_t block_size = 5;

/// A byte no fresh state's header holds.
constexpr unsigned char filler = 0xAB;

} // namespace

TEST_CASE("a borrowed view is the owner's own elements", "[raw]") {
    sq::raw::Buffer<double> owner(4);
    const auto view = sq::raw::borrow(owner.span().data(), owner.size());
    CHECK(view.data() == owner.span().data());
    CHECK(view.size() == 4);
    view.back() = written;
    CHECK(owner.span().back() == written);
}

TEST_CASE("a borrowed view of nothing may be null, of something not", "[raw]") {
    CHECK(sq::raw::borrow(static_cast<double *>(nullptr), 0).empty());
    CHECK_THROWS_AS(sq::raw::borrow(static_cast<double *>(nullptr), 1), PreconditionError);
}

TEST_CASE("borrowed doubles are refused off an 8-byte boundary", "[raw]") {
    Bytes<4 * sizeof(double)> memory;
    const auto doubles = sq::raw::borrow_doubles(memory.bytes.data(), 4);
    CHECK(doubles.size() == 4);
    CHECK_THROWS_AS(sq::raw::borrow_doubles(std::span(memory.bytes).subspan(1).data(), 1),
                    PreconditionError);
    CHECK_THROWS_AS(sq::raw::borrow_doubles(nullptr, 0), PreconditionError);
}

TEST_CASE("borrowed integers are the bytes' own, refused off a 4-byte boundary", "[raw]") {
    Bytes<4 * sizeof(int)> memory;
    const auto ints = sq::raw::borrow_ints(memory.bytes.data(), 4);
    CHECK(ints.size() == 4);
    constexpr int seven = 7;
    ints.back() = seven;
    CHECK(sq::raw::borrow_ints(memory.bytes.data(), 4).back() == seven);
    CHECK_THROWS_AS(sq::raw::borrow_ints(std::span(memory.bytes).subspan(1).data(), 1),
                    PreconditionError);
    CHECK_THROWS_AS(sq::raw::borrow_ints(nullptr, 0), PreconditionError);
}

TEST_CASE("a state starts with no rows and no doubles", "[raw]") {
    Bytes<State::bytes()> memory;
    std::ranges::fill(memory.bytes, filler);
    State::initialize(memory.bytes.data());
    const State state(memory.bytes.data());
    CHECK(state.count() == 0);
    CHECK(state.doubles().empty());
    CHECK(state.storage() == nullptr);
    CHECK(state.owner() == nullptr);
}

TEST_CASE("a state keeps the doubles its owner gives, and their owner", "[raw]") {
    Owner owner;
    Bytes<block_size * sizeof(double)> storage;
    Bytes<State::bytes()> memory;
    State::initialize(memory.bytes.data());
    const State state(memory.bytes.data());
    state.give(storage.bytes.data(), block_size, owner);
    state.count() = rows;
    std::ranges::fill(state.doubles(), written);
    CHECK(state.doubles().size() == block_size);
    CHECK(state.storage() == storage.bytes.data());
    CHECK(state.storage_bytes() == block_size * sizeof(double));
    CHECK(state.owner() == &owner);
    CHECK(state.count() == rows);
    CHECK(std::ranges::all_of(state.doubles(), [](double v) { return v == written; }));
    // Doubles are given once: a second give is a bug.
    CHECK_THROWS_AS(state.give(storage.bytes.data(), 1, owner), PreconditionError);
}

TEST_CASE("a state copied byte for byte is the same state", "[raw]") {
    Owner owner;
    Bytes<block_size * sizeof(double)> storage;
    Bytes<State::bytes()> memory;
    State::initialize(memory.bytes.data());
    const State state(memory.bytes.data());
    state.give(storage.bytes.data(), block_size, owner);
    state.count() = rows;
    Bytes<State::bytes()> moved;
    std::ranges::copy(memory.bytes, moved.bytes.begin());
    const State copy(moved.bytes.data());
    CHECK(copy.count() == rows);
    CHECK(copy.storage() == storage.bytes.data());
    CHECK(copy.owner() == &owner);
}

TEST_CASE("a state lent an arena's doubles has no owner to free them", "[raw]") {
    Bytes<block_size * sizeof(double)> arena;
    Bytes<State::bytes()> memory;
    State::initialize(memory.bytes.data());
    const State state(memory.bytes.data());
    state.lend(arena.bytes.data(), block_size);
    CHECK(state.doubles().size() == block_size);
    CHECK(state.storage() == arena.bytes.data());
    CHECK(state.owner() == nullptr);
    // Doubles are kept once, lent or given: a second is a bug.
    Owner owner;
    CHECK_THROWS_AS(state.give(arena.bytes.data(), 1, owner), PreconditionError);
    CHECK_THROWS_AS(state.lend(arena.bytes.data(), 1), PreconditionError);
}

TEST_CASE("a state forgotten has no rows and no doubles", "[raw]") {
    Owner owner;
    Bytes<block_size * sizeof(double)> storage;
    Bytes<State::bytes()> memory;
    State::initialize(memory.bytes.data());
    const State state(memory.bytes.data());
    state.give(storage.bytes.data(), block_size, owner);
    state.count() = rows;
    state.forget();
    CHECK(state.count() == 0);
    CHECK(state.storage() == nullptr);
    CHECK(state.owner() == nullptr);
    CHECK(state.doubles().empty());
}

TEST_CASE("a state's memory is refused null or off an 8-byte boundary", "[raw]") {
    Owner owner;
    Bytes<State::bytes() + boundary> memory;
    CHECK_THROWS_AS(State::initialize(nullptr), PreconditionError);
    CHECK_THROWS_AS(State(std::span(memory.bytes).subspan(boundary / 2).data()), PreconditionError);
    State::initialize(memory.bytes.data());
    const State state(memory.bytes.data());
    CHECK_THROWS_AS(state.give(std::span(memory.bytes).subspan(1).data(), 1, owner),
                    PreconditionError);
    CHECK(state.storage() == nullptr);
}
