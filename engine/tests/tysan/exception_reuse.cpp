/// @file
/// The hook's test program: one exception type thrown after another of the
/// same size, so the second is built in the memory the first left. Nothing in
/// it is a fault; TypeSanitizer on macOS reports it without the hook
/// (aligned_alloc_hook.cpp).
#include <cstdio>

namespace {

/// The first exception: a pointer where the second's vtable pointer goes.
struct Plain {
    /// What the pointer points at, which nothing reads.
    const int *target;
};

/// The second exception: a vtable pointer, written by its constructor.
struct Polymorphic {
    virtual ~Polymorphic() = default;
};

static_assert(sizeof(Plain) == sizeof(Polymorphic), "the second must reuse the first's memory");

/// What the first exception points at.
constexpr int pointed = 0;

} // namespace

/// Throw a Plain, then a Polymorphic, and catch each.
/// @return 0: neither throw is a fault.
int main() {
    try {
        throw Plain{&pointed};
    } catch (const Plain &) {
    }
    try {
        throw Polymorphic{};
    } catch (const Polymorphic &) {
    }
    std::puts("exception_reuse: no report");
    return 0;
}
