/// @file
/// The C++ references' open list (spec §2 and §4.4 of
/// docs/specs/native-engine-phase-3b.md): every point of test_reference.cpp's
/// grid where sqlearn's double answer is more than 4 ULPs (in x for ppf and
/// isf) from the correctly rounded 50-digit answer, until Tasks 5 to 8 of
/// Phase 3b bring each family to the bar. Its own list, apart from
/// validate_dist's: the two grids differ.
///
/// The rules: a point past 4 ULPs that is not listed fails; a listed point
/// within 4 ULPs, or no longer measured, fails ("remove it"); a listed point
/// measuring worse than recorded on a place fails; and the list's counts are
/// held below, each function's on each place and the total, equal to what the
/// list has: a fix lowers the list and the counts together, and they only
/// move down: an entry leaves, none joins. An entry names its call as the SQL function reads it and
/// the ULPs measured, and the places it holds on: where places measure differently they are
/// separate entries, so each place's ratchet is its own measurement.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <string_view>

namespace sq::dist::testing {

/// Where an entry of the open list holds: the places it is past the bar on, as
/// a set of bits (namespace place); an entry listed on one place alone is
/// within the bar on the others, where listing it fails.
namespace place {
inline constexpr std::uint8_t macos = 1;         ///< macOS.
inline constexpr std::uint8_t linux_ = 2;        ///< Linux, arm64 and x64.
inline constexpr std::uint8_t windows = 4;       ///< Windows.
inline constexpr std::uint8_t unix_ = 3;         ///< macOS and Linux.
inline constexpr std::uint8_t macos_windows = 5; ///< macOS and Windows.
inline constexpr std::uint8_t linux_windows = 6; ///< Linux and Windows.
inline constexpr std::uint8_t all = 7;           ///< Every place.
} // namespace place

/// The place this test runs on.
#if defined(__APPLE__)
inline constexpr std::uint8_t this_place = place::macos;
#elif defined(_WIN32)
inline constexpr std::uint8_t this_place = place::windows;
#else
inline constexpr std::uint8_t this_place = place::linux_;
#endif

/// The distance recorded for a defect (an infinity or a 0 against the other),
/// which has none in ULPs.
inline constexpr std::uint64_t defect_ulps = UINT64_MAX;

/// A point past the bar.
struct OpenPoint {
    std::string_view call; ///< The call, as test_reference.cpp names it.
    std::uint64_t ulps;    ///< The ULPs measured, the worst of its places.
    std::uint8_t places;   ///< Where it holds (namespace place).
};

/// A function's count of entries on each place.
struct OpenListCap {
    std::string_view function; ///< "norm_pdf", for one.
    std::size_t macos;         ///< Its entries holding on macOS.
    std::size_t linux_;        ///< Its entries holding on Linux.
    std::size_t windows;       ///< Its entries holding on Windows.
};

inline constexpr std::array<OpenPoint, 0> open_list{};

/// Each function's count of entries on each place, and the list's total: they
/// equal the list's counts, so every fix lowers the list and these numbers
/// together (a test holds each equal), and they only move down.
inline constexpr std::array<OpenListCap, 0> open_list_caps{};
inline constexpr std::size_t open_list_cap_total = 0;

} // namespace sq::dist::testing
