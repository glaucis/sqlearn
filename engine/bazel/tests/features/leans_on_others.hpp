/// @file
/// A header that names std::size_t without including <cstddef>: it
/// compiles only after a header that includes it, and fails alone.
#pragma once

/// Nothing.
inline std::size_t nothing() {
    return 0;
}
