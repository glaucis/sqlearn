/// @file
/// TypeSanitizer's missing hook on macOS: aligned_alloc.
///
/// TypeSanitizer keeps the type last stored at each address, and forgets a
/// block's types when an allocation function it hooks hands the block out.
/// On macOS its runtime (Homebrew LLVM 23.1.6) hooks malloc, calloc, realloc,
/// valloc and posix_memalign, not aligned_alloc, which libc++abi takes every
/// exception's memory from. So a thrown object built where a freed object of
/// another type was is reported as an aliasing violation, which it is not
/// (#87). This library, loaded by every program of the tysan flavour
/// (SQ_TYSAN_HOOK, engine/cmake/hardening.cmake), hooks aligned_alloc the way
/// the runtime hooks the others. It is no part of sqlearn: no other flavour
/// and no wheel has it.
#include <sanitizer/tysan_interface.h>

#include <cstddef>
#include <cstdlib>

namespace {

/// Allocate as aligned_alloc does, and forget the types the block held.
/// dyld applies no image's interposing to that image itself, so the call
/// below is the system's aligned_alloc.
/// @param alignment The alignment asked for.
/// @param size The bytes asked for.
/// @return The block, or null as aligned_alloc returned it.
void *untyped_aligned_alloc(std::size_t alignment, std::size_t size) {
    void *block = std::aligned_alloc(alignment, size);
    if (block != nullptr) {
        __tysan_set_type_unknown(block, size);
    }
    return block;
}

/// One entry of dyld's interposing table: calls to `replacee` from every
/// other image go to `replacement`.
struct Interposing {
    /// The function called instead.
    void *(*replacement)(std::size_t, std::size_t);
    /// The function whose calls are replaced.
    void *(*replacee)(std::size_t, std::size_t);
};

/// The table dyld reads when it loads this library. A program's own table
/// is ignored, so the hook has to be a library.
[[gnu::used, gnu::section("__DATA,__interpose")]] const Interposing interposing{
    .replacement = untyped_aligned_alloc,
    .replacee = std::aligned_alloc,
};

} // namespace
