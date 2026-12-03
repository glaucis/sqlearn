/// @file
/// A header of the library b, on a (BUILD.bazel).
#pragma once

#include "engine/bazel/tests/features/a.hpp"

/// Two.
inline int b_value() {
    return a_value() + 1;
}
