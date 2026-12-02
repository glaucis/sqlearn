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
using sq::raw::StateMemory;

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

TEST_CASE("a state starts with no rows and no block", "[raw]") {
    Bytes<StateMemory::bytes(3)> memory;
    std::ranges::fill(memory.bytes, filler);
    StateMemory::initialize(memory.bytes.data());
    const StateMemory state(memory.bytes.data(), 3);
    CHECK(state.count() == 0);
    CHECK(state.block().empty());
    CHECK(state.doubles().size() == 3);
}

TEST_CASE("a state's header and doubles do not overlap", "[raw]") {
    Bytes<StateMemory::bytes(2)> memory;
    StateMemory::initialize(memory.bytes.data());
    const StateMemory state(memory.bytes.data(), 2);
    state.count() = rows;
    std::ranges::fill(state.doubles(), -1.0);
    CHECK(state.count() == rows);
    CHECK(state.block().empty());
    CHECK(std::ranges::all_of(state.doubles(), [](double v) { return v == -1.0; }));
    CHECK(static_cast<void *>(state.doubles().data()) != static_cast<void *>(memory.bytes.data()));
}

TEST_CASE("a state keeps the block it is given, and its copies share it", "[raw]") {
    sq::raw::Buffer<double> arena(block_size);
    Bytes<StateMemory::bytes(1)> memory;
    StateMemory::initialize(memory.bytes.data());
    const StateMemory state(memory.bytes.data(), 1);
    state.give_block(arena.span());
    state.count() = rows;
    CHECK(state.block().data() == arena.span().data());
    CHECK(state.block().size() == block_size);
    // The owner may move a state byte for byte: the copy is the same state.
    Bytes<StateMemory::bytes(1)> moved;
    std::ranges::copy(memory.bytes, moved.bytes.begin());
    const StateMemory copy(moved.bytes.data(), 1);
    CHECK(copy.count() == rows);
    CHECK(copy.block().data() == arena.span().data());
    CHECK(copy.block().size() == block_size);
}

TEST_CASE("a state's memory is refused null or off an 8-byte boundary", "[raw]") {
    Bytes<StateMemory::bytes(1) + boundary> memory;
    CHECK_THROWS_AS(StateMemory::initialize(nullptr), PreconditionError);
    CHECK_THROWS_AS(StateMemory(std::span(memory.bytes).subspan(boundary / 2).data(), 1),
                    PreconditionError);
}
