// The toolchains' probe (engine/bazel/toolchain/probe/BUILD.bazel): one file
// that each toolchain compiles, links and runs.
#include <cstdio>

int main() {
    std::puts("hello from sqlearn's Bazel toolchain");
    return 0;
}
