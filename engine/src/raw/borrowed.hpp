/// @file
/// Views of memory another library owns, such as DuckDB's vectors, its
/// aggregate states and its arenas: the raw layer's one place where a pointer
/// that library gives becomes a std::span (ADR 0065). Nothing here allocates
/// or frees; the owner keeps the memory alive for as long as a view is used.
#pragma once

#include "core/expects.hpp"

#include <cstddef>
#include <cstdint>
#include <memory>
#include <span>

namespace sq::raw {

// The views below pair a pointer with the count its owner vouches for: the
// raw layer's exemption from -Wunsafe-buffer-usage is marked here, around
// these lines alone, as raw/buffer.hpp marks its own, since this header is
// compiled into the files that include it.
#if defined(__clang__)
#pragma clang unsafe_buffer_usage begin
#endif

/// Return a view of the `count` elements at `data`, which another library
/// owns.
/// @tparam T The element type.
/// @param data The first element; null only when `count` is 0.
/// @param count How many elements the owner says are there.
/// @return The view.
/// @throws sq::core::PreconditionError when `data` is null and `count` is
///         not 0.
template <class T> [[nodiscard]] std::span<T> borrow(T *data, std::size_t count) {
    SQ_EXPECTS(data != nullptr || count == 0);
    return {data, count};
}

/// Return a view of `count` doubles in the bytes at `bytes`, which another
/// library gave (an arena's allocation) on an 8-byte boundary.
/// @param bytes The first byte.
/// @param count How many doubles the bytes hold.
/// @return The view.
/// @throws sq::core::PreconditionError when `bytes` is null or off an 8-byte
///         boundary.
[[nodiscard]] inline std::span<double> borrow_doubles(unsigned char *bytes, std::size_t count) {
    SQ_EXPECTS(bytes != nullptr);
    // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast): an address's alignment
    SQ_EXPECTS(reinterpret_cast<std::uintptr_t>(bytes) % alignof(double) == 0);
    // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast): the bytes as doubles
    return {reinterpret_cast<double *>(bytes), count};
}

/// One aggregate state in memory another library allocated (a DuckDB
/// aggregate's state): a count, a block of doubles borrowed from that
/// library's arena, then `doubles` doubles of the state's own. A view: the
/// owner allocates, moves and frees the memory; initialize() starts a
/// state's life in it, before any view of it is made. The memory may be
/// copied byte for byte (the count, the block's address and the doubles
/// alike), so the block must outlive every copy: the arena's owner keeps it.
class StateMemory {
public:
    /// Return the bytes a state of `doubles` doubles takes.
    /// @param doubles The state's own doubles.
    /// @return Its header's bytes, then the doubles'.
    [[nodiscard]] static constexpr std::size_t bytes(std::size_t doubles) {
        return sizeof(Header) + (doubles * sizeof(double));
    }

    /// Start a state's life in `memory`: a count of 0 and no block. Its
    /// doubles are left as they are, for the state's own code to set.
    /// @param memory At least bytes(doubles) bytes, on an 8-byte boundary.
    /// @throws sq::core::PreconditionError when `memory` is null or off an
    ///         8-byte boundary.
    static void initialize(unsigned char *memory) {
        std::construct_at(header_at(memory), Header{});
    }

    /// View the state initialize() started in `memory`.
    /// @param memory At least bytes(doubles) bytes, on an 8-byte boundary.
    /// @param doubles The state's own doubles.
    /// @throws sq::core::PreconditionError when `memory` is null or off an
    ///         8-byte boundary.
    StateMemory(unsigned char *memory, std::size_t doubles)
        : header_(header_at(memory)),
          // NOLINTNEXTLINE(cppcoreguidelines-pro-bounds-pointer-arithmetic): past the header
          doubles_(borrow_doubles(memory + sizeof(Header), doubles)) {}

    /// Return the state's count, to read and set.
    /// @return The count.
    [[nodiscard]] std::uint64_t &count() const noexcept { return header_->count; }

    /// Return the state's own doubles, to read and write.
    /// @return All `doubles` of them.
    [[nodiscard]] std::span<double> doubles() const noexcept { return doubles_; }

    /// Return the block given to this state, to read and write.
    /// @return The block; empty until give_block().
    [[nodiscard]] std::span<double> block() const noexcept {
        return {header_->block, header_->block_size};
    }

    /// Keep `block`, memory the arena's owner keeps alive, as this state's
    /// block. It is the state's from then on, and goes with its copies.
    /// @param block The block.
    void give_block(std::span<double> block) const noexcept {
        header_->block = block.data();
        header_->block_size = block.size();
    }

private:
    /// What a state's memory starts with.
    struct Header {
        /// The rows the state holds.
        std::uint64_t count = 0;
        /// The block's first double, or null.
        double *block = nullptr;
        /// The block's doubles.
        std::size_t block_size = 0;
    };

    /// Return the header at `memory`.
    /// @param memory A state's memory, on an 8-byte boundary.
    /// @return The header.
    static Header *header_at(unsigned char *memory) {
        SQ_EXPECTS(memory != nullptr);
        // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast): an address's alignment
        SQ_EXPECTS(reinterpret_cast<std::uintptr_t>(memory) % alignof(Header) == 0);
        // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast): the bytes as the header
        return reinterpret_cast<Header *>(memory);
    }

    Header *header_;
    std::span<double> doubles_;
};

#if defined(__clang__)
#pragma clang unsafe_buffer_usage end
#endif

} // namespace sq::raw
