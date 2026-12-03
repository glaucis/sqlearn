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

/// Return a view of `count` ints in the bytes at `bytes`, which another
/// library gave (an allocator's block, LAPACK's integer workspace in it) on
/// an int's boundary.
/// @param bytes The first byte.
/// @param count How many ints the bytes hold.
/// @return The view.
/// @throws sq::core::PreconditionError when `bytes` is null or off an int's
///         boundary.
[[nodiscard]] inline std::span<int> borrow_ints(unsigned char *bytes, std::size_t count) {
    SQ_EXPECTS(bytes != nullptr);
    // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast): an address's alignment
    SQ_EXPECTS(reinterpret_cast<std::uintptr_t>(bytes) % alignof(int) == 0);
    // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast): the bytes as ints
    return {reinterpret_cast<int *>(bytes), count};
}

/// One aggregate state in memory another library allocated (a DuckDB
/// aggregate's state): a header alone, of a count and the state's doubles,
/// which live elsewhere: lent from an arena that frees them with itself, or
/// given by an owner (that library's allocator) and freed through it. A view: the library
/// allocates, moves and frees the header's memory; initialize() starts a state's life in it, before
/// any view of it is made. The header may be copied byte for byte (moved by its library), and the
/// copy is the same state; the library frees each state once, which is when its doubles are given
/// back.
/// @tparam Owner The allocator the doubles come from: it outlives every
///         state, and frees what it gave.
template <class Owner> class StateMemory {
public:
    /// Return the bytes a state's header takes.
    /// @return The header's bytes.
    [[nodiscard]] static constexpr std::size_t bytes() { return sizeof(Header); }

    /// Start a state's life in `memory`: a count of 0 and no doubles.
    /// @param memory At least bytes() bytes, on an 8-byte boundary.
    /// @throws sq::core::PreconditionError when `memory` is null or off an
    ///         8-byte boundary.
    static void initialize(unsigned char *memory) {
        std::construct_at(header_at(memory), Header{});
    }

    /// View the state initialize() started in `memory`.
    /// @param memory At least bytes() bytes, on an 8-byte boundary.
    /// @throws sq::core::PreconditionError when `memory` is null or off an
    ///         8-byte boundary.
    explicit StateMemory(unsigned char *memory) : header_(header_at(memory)) {}

    /// Return the state's count, to read and set.
    /// @return The count.
    [[nodiscard]] std::uint64_t &count() const noexcept { return header_->count; }

    /// Return the state's doubles, to read and write.
    /// @return All of them; empty until give().
    [[nodiscard]] std::span<double> doubles() const {
        if (header_->storage == nullptr) {
            return {};
        }
        return borrow_doubles(header_->storage, header_->doubles);
    }

    /// Return the allocator the doubles came from.
    /// @return It, or null before give() and for an arena's (lend()).
    [[nodiscard]] Owner *owner() const noexcept { return header_->owner; }

    /// Return the doubles' memory as the owner gave it, to give back.
    /// @return Its first byte, or null before give().
    [[nodiscard]] unsigned char *storage() const noexcept { return header_->storage; }

    /// Return the bytes the owner gave.
    /// @return doubles · 8.
    [[nodiscard]] std::size_t storage_bytes() const noexcept {
        return header_->doubles * sizeof(double);
    }

    /// Keep `doubles` doubles at `storage`, which `owner` allocated and
    /// frees when the state is destroyed, as this state's.
    /// @param storage The first byte, on an 8-byte boundary.
    /// @param doubles How many doubles it holds.
    /// @param owner The allocator that gave it, which frees it.
    /// @throws sq::core::PreconditionError when the state has doubles
    ///         already, or `storage` is null or off an 8-byte boundary.
    void give(unsigned char *storage, std::size_t doubles, Owner &owner) const {
        keep(storage, doubles, &owner);
    }

    /// Keep `doubles` doubles at `storage`, an arena's, which its owner frees
    /// with the arena and never one by one, as this state's: owner() stays
    /// null.
    /// @param storage The first byte, on an 8-byte boundary.
    /// @param doubles How many doubles it holds.
    /// @throws sq::core::PreconditionError when the state has doubles
    ///         already, or `storage` is null or off an 8-byte boundary.
    void lend(unsigned char *storage, std::size_t doubles) const {
        keep(storage, doubles, nullptr);
    }

    /// Forget the doubles, given back to their owner, leaving a state of no
    /// rows.
    void forget() const noexcept { *header_ = Header{}; }

private:
    /// What a state's memory holds.
    struct Header {
        /// The rows the state holds.
        std::uint64_t count = 0;
        /// The doubles' first byte, or null.
        unsigned char *storage = nullptr;
        /// How many doubles.
        std::size_t doubles = 0;
        /// The allocator that gave them, or null.
        Owner *owner = nullptr;
    };

    /// Keep the doubles at `storage`, and who frees them.
    /// @param storage The first byte, on an 8-byte boundary.
    /// @param doubles How many doubles it holds.
    /// @param owner The allocator that frees them, or null for an arena's.
    void keep(unsigned char *storage, std::size_t doubles, Owner *owner) const {
        SQ_EXPECTS(header_->storage == nullptr);
        (void)borrow_doubles(storage, doubles);
        header_->storage = storage;
        header_->doubles = doubles;
        header_->owner = owner;
    }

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
};

#if defined(__clang__)
#pragma clang unsafe_buffer_usage end
#endif

} // namespace sq::raw
