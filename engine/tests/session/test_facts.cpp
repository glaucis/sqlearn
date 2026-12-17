/// @file
/// A file's facts: what a rewrite, a replace by rename and nothing at all do
/// to them, on each place, each test on a file of its own.
#include "core/error.hpp"
#include "session/facts.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <atomic>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <fstream>
// std::ios: misc-include-cleaner wants it, include-what-you-use takes it from
// <fstream>.
#include <ios> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <system_error>
#include <thread>
#include <utility>

#if defined(__linux__)
#include <linux/magic.h>
#include <sys/statfs.h>

#include <format>
#endif

namespace {

using sq::core::UserError;
using sq::session::file_facts;
using sq::session::FileFacts;

/// A folder of its own, removed with it.
struct Folder {
    std::filesystem::path path;
    Folder() {
        static std::atomic<int> counter = 0;
        path = std::filesystem::temp_directory_path() /
               ("sqlearn_facts_" +
                std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()) + "_" +
                std::to_string(counter++));
        std::filesystem::create_directories(path);
    }
    Folder(const Folder &) = delete;
    Folder(Folder &&) = delete;
    Folder &operator=(const Folder &) = delete;
    Folder &operator=(Folder &&) = delete;
    ~Folder() {
        std::error_code ec;
        std::filesystem::remove_all(path, ec);
    }
};

/// Write `text` as the whole of `file`.
void write(const std::filesystem::path &file, std::string_view text) {
    std::ofstream out(file, std::ios::binary | std::ios::trunc);
    out << text;
    out.close();
    REQUIRE(out);
}

/// Wait past the coarsest time step seen (Windows', about 2 ms in the trial,
/// T13; a Linux kernel without fine-grained timestamps, a few ms), so the next
/// write lands in a later tick than the last.
void next_tick() {
    constexpr std::chrono::milliseconds coarsest_step{100};
    std::this_thread::sleep_for(coarsest_step);
}

/// The message of the UserError reading `path`'s facts raises.
std::string refusal(const std::filesystem::path &path) {
    try {
        static_cast<void>(file_facts(path));
    } catch (const UserError &error) {
        return error.message();
    }
    FAIL("no UserError for " << path.string());
    return {};
}

#if defined(__linux__)
/// The name of the file system holding `path`, for a skip's reason.
std::string file_system_of(const std::filesystem::path &path) {
    struct statfs found{};
    if (statfs(path.c_str(), &found) != 0) {
        return "an unknown file system";
    }
    switch (static_cast<unsigned long>(found.f_type)) {
    case EXT4_SUPER_MAGIC:
        return "ext2/3/4";
    case XFS_SUPER_MAGIC:
        return "xfs";
    case BTRFS_SUPER_MAGIC:
        return "btrfs";
    case TMPFS_MAGIC:
        return "tmpfs";
    case OVERLAYFS_SUPER_MAGIC:
        return "overlayfs";
    case NFS_SUPER_MAGIC:
        return "nfs";
    default:
        return std::format("the file system of magic {:#x}",
                           static_cast<unsigned long>(found.f_type));
    }
}
#endif

} // namespace

TEST_CASE("the facts of an unchanged file are equal") {
    const Folder folder;
    const auto file = folder.path / "a.csv";
    write(file, "x\n1\n");
    const FileFacts first = file_facts(file);
    next_tick();
    const FileFacts second = file_facts(file);
    CHECK(first == second);
    CHECK(first.path == std::filesystem::canonical(file).string());
    CHECK(first.size == 4);
    CHECK(first.mtime_ns != 0);
    CHECK(first.ctime_ns != 0);
}

TEST_CASE("a rewrite of the same size moves the change time even with the modification time "
          "put back") {
    const Folder folder;
    const auto file = folder.path / "a.csv";
    write(file, "x\n1\n");
    const auto written = std::filesystem::last_write_time(file);
    const FileFacts before = file_facts(file);
    next_tick();
    write(file, "x\n2\n");
    std::filesystem::last_write_time(file, written);
    const FileFacts after = file_facts(file);
    INFO("before: mtime " << before.mtime_ns << ", ctime " << before.ctime_ns);
    INFO("after:  mtime " << after.mtime_ns << ", ctime " << after.ctime_ns);
    CHECK(after.size == before.size);
    CHECK(after.mtime_ns == before.mtime_ns);
    CHECK(after.ctime_ns != before.ctime_ns);
    CHECK(after != before);
}

TEST_CASE("a replace by rename gives another identity") {
    const Folder folder;
    const auto file = folder.path / "a.csv";
    const auto other = folder.path / "b.csv";
    write(file, "x\n1\n");
    write(other, "x\n2\n");
    const FileFacts before = file_facts(file);
    std::filesystem::rename(other, file);
    const FileFacts after = file_facts(file);
    INFO("before: identity " << before.identity_high << ":" << before.identity);
    INFO("after:  identity " << after.identity_high << ":" << after.identity);
    CHECK(after.path == before.path);
    CHECK(after.device == before.device);
    CHECK(std::pair(after.identity_high, after.identity) !=
          std::pair(before.identity_high, before.identity));
}

TEST_CASE("a missing file is a UserError naming it") {
    const Folder folder;
    const auto file = folder.path / "missing.csv";
    const std::string message = refusal(file);
    INFO(message);
    CHECK(message.contains(file.string()));
}

TEST_CASE("a folder is a UserError naming it") {
    const Folder folder;
    const std::string message = refusal(folder.path);
    INFO(message);
    CHECK(message.contains(folder.path.string()));
}

TEST_CASE("a refusal's reason ends with one full stop") {
    // Windows' system messages end with their own full stop (and a line
    // break): the reason says it once.
    const Folder folder;
    const std::string message = refusal(folder.path / "missing.csv");
    INFO(message);
    CHECK_FALSE(message.contains(".."));
    CHECK_FALSE(message.contains('\n'));
    CHECK_FALSE(message.contains('\r'));
}

#if defined(_WIN32)
TEST_CASE("a name with a lone surrogate is a UserError, never a crash") {
    // NTFS and ReFS keep any 16-bit units in a name, a lone surrogate among
    // them, which UTF-8 cannot spell.
    const Folder folder;
    const auto file = folder.path / std::filesystem::path(std::wstring(L"a\xD800.csv"));
    {
        std::ofstream out(file, std::ios::binary);
        out << "x\n1\n";
    }
    REQUIRE(std::filesystem::exists(file));
    const std::string message = refusal(file);
    INFO(message);
    CHECK(message.contains("not valid Unicode"));
}
#endif

TEST_CASE("a birth time is given on every place, where its file system keeps one") {
    const Folder folder;
    const auto file = folder.path / "a.csv";
    write(file, "x\n1\n");
    const FileFacts facts = file_facts(file);
#if defined(__linux__)
    if (!facts.birth_ns) {
        SKIP("statx gives no birth time on " + file_system_of(folder.path));
    }
#endif
    REQUIRE(facts.birth_ns.has_value());
    const std::int64_t birth = facts.birth_ns.value_or(0);
    CHECK(birth != 0);
    CHECK(birth <= facts.mtime_ns);
}
