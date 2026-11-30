/// @file
/// The raw layer's demangling: the one place sqlearn's C++ frees memory the
/// C++ runtime allocated with malloc (ADR 0065). MSVC's names need no
/// demangling, only their kind's word dropped.
#include "raw/demangle.hpp"

#include <string>

#if defined(_MSC_VER) && !defined(__clang__)

#include <array>
#include <string_view>

namespace sq::raw {

std::string demangle(const char *mangled) {
    std::string_view name(mangled);
    // MSVC's type_info::name() starts with the type's kind.
    constexpr std::array<std::string_view, 4> kinds{"class ", "struct ", "union ", "enum "};
    for (const std::string_view kind : kinds) {
        if (name.starts_with(kind)) {
            name.remove_prefix(kind.size());
            break;
        }
    }
    return std::string(name);
}

} // namespace sq::raw

#else

#include <cxxabi.h>

#include <cstdlib>
#include <memory>

namespace sq::raw {

namespace {

/// The deleter of __cxa_demangle's text: std::free, as its contract asks.
struct FreeText {
    void operator()(char *text) const noexcept {
        // The runtime mallocs the text, and only free may release it.
        // NOLINTNEXTLINE(cppcoreguidelines-no-malloc,cppcoreguidelines-owning-memory)
        std::free(text);
    }
};

} // namespace

std::string demangle(const char *mangled) {
    // No buffer and no status: __cxa_demangle allocates the text, and gives
    // null when the name does not demangle.
    const std::unique_ptr<char, FreeText> text{
        abi::__cxa_demangle(mangled, nullptr, nullptr, nullptr)};
    if (text == nullptr) {
        return mangled;
    }
    return text.get();
}

} // namespace sq::raw

#endif
