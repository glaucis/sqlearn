/// @file
/// The files a replay runs, one place for the four replays: each argument is
/// a file, or a folder whose files are run in name order. A replay's test
/// names its corpus by its folder, so its command line stays short however
/// many files the corpus keeps (Windows refuses a command line past 32,767
/// characters, which 500 files' paths reach).
#pragma once

#include <algorithm>
#include <cstddef>
#include <filesystem>
#include <iostream>
#include <span>
#include <string_view>
#include <system_error>
#include <vector>

namespace sq::fuzz {

/// The files the arguments name, each folder's files in name order in its
/// place; a folder is read one level deep.
/// @param program The replay's name, for the messages.
/// @param arguments The arguments after the program's name.
/// @param good Set to false when an argument names nothing, or a folder
///             that cannot be read or holds no file.
/// @return The files, in the arguments' order.
/// @throws std::bad_alloc when there is no memory for the list.
[[nodiscard]] inline std::vector<std::filesystem::path>
replay_inputs(std::string_view program, std::span<char *const> arguments, bool &good) {
    std::vector<std::filesystem::path> files;
    for (const char *argument : arguments) {
        const std::filesystem::path named{argument};
        std::error_code error;
        if (!std::filesystem::is_directory(named, error)) {
            // A file, or nothing: the replay says so when it cannot read it.
            files.push_back(named);
            continue;
        }
        std::vector<std::filesystem::path> held;
        for (std::filesystem::directory_iterator entry{named, error}, end; !error && entry != end;
             entry.increment(error)) {
            // A runfiles tree's files are links: is_regular_file follows them.
            std::error_code kind;
            if (std::filesystem::is_regular_file(entry->path(), kind)) {
                held.push_back(entry->path());
            }
        }
        if (error) {
            std::cerr << program << ": cannot read the folder " << named.string() << ": "
                      << error.message() << "\n";
            good = false;
            continue;
        }
        if (held.empty()) {
            std::cerr << program << ": the folder " << named.string() << " holds no file\n";
            good = false;
            continue;
        }
        std::ranges::sort(held);
        files.insert(files.end(), held.begin(), held.end());
    }
    return files;
}

/// Say how many files a replay ran, so a test can hold it to the folder's
/// count.
/// @param program The replay's name.
/// @param count The number of files run.
inline void say_replayed(std::string_view program, std::size_t count) {
    std::cout << program << ": " << count << " files replayed\n";
}

} // namespace sq::fuzz
