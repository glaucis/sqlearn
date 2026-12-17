/// @file
/// A file's facts, one way a place: `stat` on macOS, `statx` on Linux (for
/// its birth time), the file's attributes on Windows (opened for them alone).
#include "session/facts.hpp"

#include "core/error.hpp"

#include <cstdint>
#include <filesystem>
#include <format>
#include <limits>
#include <optional>
#include <string>
#include <system_error>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <array>
#include <bit>
#elif defined(__linux__)
#include <fcntl.h>
#include <linux/stat.h>
#include <sys/stat.h>

#include <cerrno>
#else
#include <sys/stat.h>

#include <cerrno>
#include <ctime>
#endif

namespace sq::session {

namespace {

constexpr std::int64_t billion = 1'000'000'000;
// A time past these ends is held at the nearest: two such times compare
// equal though they differ, and the change time, which the system sets to
// the moment of a write, still moves when the file is written.
constexpr std::int64_t most = std::numeric_limits<std::int64_t>::max();
constexpr std::int64_t least = std::numeric_limits<std::int64_t>::min();
#if defined(__linux__)
constexpr unsigned minor_bits = 32U; // a device number's minor half, below its major
#endif

/// A path as UTF-8 text, whatever the place's own encoding: Windows'
/// `string()` throws for a name its code page cannot spell.
std::string utf8(const std::filesystem::path &path) {
    const auto text = path.u8string();
    return {text.begin(), text.end()};
}

/// A path as UTF-8 text for a message: a name UTF-8 cannot spell (a lone
/// surrogate in a Windows name) shown by what it is, never a crash.
std::string shown(const std::filesystem::path &path) {
    try {
        return utf8(path);
    } catch (const std::system_error &) {
        return "a file whose name is not valid Unicode";
    }
}

/// The error for a file whose facts cannot be read.
/// @param path The file, as the caller named it.
/// @param why Why, one sentence, with or without its full stop (a system's
///        message may end with one, and with a line break).
core::UserError unreadable(const std::filesystem::path &path, std::string why) {
    while (!why.empty() &&
           (why.back() == '.' || why.back() == '\n' || why.back() == '\r' || why.back() == ' ')) {
        why.pop_back();
    }
    return {std::format("The file '{}' cannot be read.", shown(path)), why + ".",
            "Check that the path names an existing file sqlearn may read."};
}

/// The real path as UTF-8 text for the facts.
/// @param path The file, as the caller named it, for the message.
/// @param real Its real path.
/// @throws core::UserError When UTF-8 cannot spell the name (a lone
///         surrogate in a Windows name): the file's facts cannot be given.
std::string real_text(const std::filesystem::path &path, const std::filesystem::path &real) {
    try {
        return utf8(real);
    } catch (const std::system_error &) {
        throw unreadable(path, "Its name is not valid Unicode, so it cannot be given as UTF-8");
    }
}

/// The error for a path that names something other than a file.
core::UserError not_a_file(const std::filesystem::path &path) {
    return {std::format("'{}' is not a file.", shown(path)),
            "It names a folder or another kind of entry, whose data is not one file's.",
            "Name a file, or a glob such as 'folder/*.parquet' for the files in a folder."};
}

#if !defined(_WIN32)
/// Seconds and nanoseconds as nanoseconds, held at the range's ends.
std::int64_t nanoseconds(std::int64_t seconds, std::int64_t nanos) {
    if (seconds >= (most / billion) - 1) {
        return most;
    }
    if (seconds <= (least / billion) + 1) {
        return least;
    }
    return (seconds * billion) + nanos;
}
#endif

#if defined(_WIN32)
/// 100 ns ticks since 1601 as nanoseconds since 1970, held at the range's
/// ends.
std::int64_t nanoseconds(std::int64_t ticks) {
    constexpr std::int64_t since_1601 = 116'444'736'000'000'000; // ticks to 1970
    constexpr std::int64_t tick = 100;
    if (ticks < least + since_1601) {
        return least;
    }
    const std::int64_t since_1970 = ticks - since_1601;
    if (since_1970 > most / tick) {
        return most;
    }
    if (since_1970 < least / tick) {
        return least;
    }
    return since_1970 * tick;
}

/// A file opened for its attributes alone, closed with it.
class Attributes {
public:
    explicit Attributes(const std::filesystem::path &path)
        : handle_(CreateFileW(path.c_str(), FILE_READ_ATTRIBUTES,
                              FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
                              OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, nullptr)) {}
    Attributes(const Attributes &) = delete;
    Attributes(Attributes &&) = delete;
    Attributes &operator=(const Attributes &) = delete;
    Attributes &operator=(Attributes &&) = delete;
    ~Attributes() {
        if (handle_ != INVALID_HANDLE_VALUE) {
            CloseHandle(handle_);
        }
    }
    [[nodiscard]] bool open() const { return handle_ != INVALID_HANDLE_VALUE; }

    /// Read one class of the file's information.
    /// @return Whether the system gave it.
    template <typename Info> bool read(FILE_INFO_BY_HANDLE_CLASS kind, Info &info) const {
        return GetFileInformationByHandleEx(handle_, kind, &info, sizeof info) != 0;
    }

private:
    HANDLE handle_;
};

/// Why the last call of the system failed.
std::string last_error() {
    return std::system_category().message(static_cast<int>(GetLastError()));
}
#endif

} // namespace

FileFacts file_facts(const std::filesystem::path &path) {
    // canonical, not weakly_canonical: the file must exist, and every link
    // resolved names the file the system reads, not the link.
    std::error_code ec;
    const auto real = std::filesystem::canonical(path, ec);
    if (ec) {
        throw unreadable(path, ec.message());
    }
#if defined(_WIN32)
    const Attributes file(real);
    if (!file.open()) {
        throw unreadable(path, last_error());
    }
    FILE_BASIC_INFO basic{};
    FILE_STANDARD_INFO standard{};
    FILE_ID_INFO id{};
    if (!file.read(FileBasicInfo, basic) || !file.read(FileStandardInfo, standard) ||
        !file.read(FileIdInfo, id)) {
        throw unreadable(path, last_error());
    }
    if (standard.Directory != 0 || (basic.FileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
        throw not_a_file(path);
    }
    const auto identity = std::bit_cast<std::array<std::uint64_t, 2>>(id.FileId);
    const std::int64_t birth = basic.CreationTime.QuadPart;
    return {.path = real_text(path, real),
            .size = static_cast<std::uint64_t>(standard.EndOfFile.QuadPart),
            .mtime_ns = nanoseconds(basic.LastWriteTime.QuadPart),
            .ctime_ns = nanoseconds(basic.ChangeTime.QuadPart),
            .birth_ns = birth == 0 ? std::nullopt : std::optional(nanoseconds(birth)),
            .identity = identity[0],
            .identity_high = identity[1],
            .device = id.VolumeSerialNumber};
#elif defined(__linux__)
    struct statx found{};
    if (statx(AT_FDCWD, real.c_str(), AT_STATX_SYNC_AS_STAT, STATX_BASIC_STATS | STATX_BTIME,
              &found) != 0) {
        throw unreadable(path, std::generic_category().message(errno));
    }
    if (!S_ISREG(found.stx_mode)) {
        throw not_a_file(path);
    }
    const auto at = [](const struct statx_timestamp &time) {
        return nanoseconds(time.tv_sec, time.tv_nsec);
    };
    return {.path = real_text(path, real),
            .size = found.stx_size,
            .mtime_ns = at(found.stx_mtime),
            .ctime_ns = at(found.stx_ctime),
            .birth_ns = (found.stx_mask & STATX_BTIME) != 0 ? std::optional(at(found.stx_btime))
                                                            : std::nullopt,
            .identity = found.stx_ino,
            .identity_high = 0,
            .device = (static_cast<std::uint64_t>(found.stx_dev_major) << minor_bits) |
                      found.stx_dev_minor};
#else
    struct stat found{};
    if (stat(real.c_str(), &found) != 0) {
        throw unreadable(path, std::generic_category().message(errno));
    }
    if (!S_ISREG(found.st_mode)) {
        throw not_a_file(path);
    }
    const auto at = [](const struct timespec &time) {
        return nanoseconds(time.tv_sec, time.tv_nsec);
    };
    return {.path = real_text(path, real),
            .size = static_cast<std::uint64_t>(found.st_size),
            .mtime_ns = at(found.st_mtimespec),
            .ctime_ns = at(found.st_ctimespec),
            .birth_ns = std::optional(at(found.st_birthtimespec)),
            .identity = found.st_ino,
            .identity_high = 0,
            .device = static_cast<std::uint32_t>(found.st_dev)};
#endif
}

} // namespace sq::session
