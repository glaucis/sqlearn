// Includes a's header: a fault in a target that reaches a through b alone,
// none in one that names a (BUILD.bazel).
#include "engine/bazel/tests/features/a.hpp"

int uses_a() {
    return a_value();
}
