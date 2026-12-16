/// @file
/// Physical memory, one function a place: no dependency, no library of ours.
#include "memory/memory.hpp"

#include <cstdint>

#if defined(__APPLE__)
#include <sys/sysctl.h>

#include <cstddef>
#elif defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#include <unistd.h>

#include <fstream>
#include <iterator>
#include <optional>
#include <string>
#endif

namespace sq::memory {

std::uint64_t physical() {
#if defined(__APPLE__)
    std::uint64_t bytes = 0;
    std::size_t size = sizeof bytes;
    if (sysctlbyname("hw.memsize", &bytes, &size, nullptr, 0) != 0) {
        return 0;
    }
    return bytes;
#elif defined(_WIN32)
    MEMORYSTATUSEX status{};
    status.dwLength = sizeof status;
    if (GlobalMemoryStatusEx(&status) == 0) {
        return 0;
    }
    return status.ullTotalPhys;
#else
    const auto pages = sysconf(_SC_PHYS_PAGES);
    const auto page = sysconf(_SC_PAGE_SIZE);
    const std::uint64_t machine =
        pages > 0 && page > 0 ? static_cast<std::uint64_t>(pages) * static_cast<std::uint64_t>(page)
                              : 0;
    // cgroup v2's limit: a container's memory, when there is one.
    std::ifstream file("/sys/fs/cgroup/memory.max");
    if (!file) {
        return physical_linux(machine, std::nullopt);
    }
    const std::string text((std::istreambuf_iterator<char>(file)),
                           std::istreambuf_iterator<char>());
    return physical_linux(machine, text);
#endif
}

} // namespace sq::memory
