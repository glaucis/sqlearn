/// @file
/// A file's facts (#115, spec 4.3): every fact its file system keeps that
/// stays the same while its data does, read without its bytes, on macOS,
/// Linux and Windows. The last-read time is never one of them: it moves when
/// anyone reads the file, sqlearn included.
#pragma once

// std::strong_ordering, the result of the defaulted <=>: include-what-you-use
// takes it from another header in some translation units.
#include <compare> // IWYU pragma: keep
#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>

namespace sq::session {

/// What a file system keeps of one file. Times are nanoseconds since 1970
/// (Windows' 100 ns ticks since 1601 converted), a time out of the range of
/// 64-bit nanoseconds (before 1678 or after 2262) held at that range's end.
struct FileFacts {
    /// The real path: absolute, every link resolved.
    std::string path;
    /// The size in bytes.
    std::uint64_t size;
    /// The modification time, which a tool can set back.
    std::int64_t mtime_ns;
    /// The change time, which the system sets and no tool can set back
    /// (Windows' `FILE_BASIC_INFO.ChangeTime`).
    std::int64_t ctime_ns;
    /// The birth time, where the file system keeps one (macOS's, Linux's
    /// through `statx`, Windows' creation time); NTFS gives a file made anew
    /// under the same name within seconds the old one (the trial, T13), so it
    /// is never the only fact relied on.
    std::optional<std::int64_t> birth_ns;
    /// The identity number's low 64 bits: the inode, or the low half of
    /// Windows' 128-bit file id (`FILE_ID_INFO`).
    std::uint64_t identity;
    /// The identity number's high 64 bits: Windows' (ReFS gives 128-bit ids);
    /// 0 on macOS and Linux. No id is ever truncated.
    std::uint64_t identity_high;
    /// The device: the file system's device number, or Windows' volume
    /// serial number.
    std::uint64_t device;
    auto operator<=>(const FileFacts &) const = default;
};

/// Read a file's facts, never its bytes. On Windows the file is opened for
/// its attributes alone, sharing reading, writing and deleting, so no writer
/// is ever blocked.
/// @param path The file.
/// @return Its facts.
/// @throws core::UserError naming the file when it cannot be read (missing,
///         no permission, a name UTF-8 cannot spell) or is not a regular file
///         (a folder, a FIFO, a device).
[[nodiscard]] FileFacts file_facts(const std::filesystem::path &path);

} // namespace sq::session
