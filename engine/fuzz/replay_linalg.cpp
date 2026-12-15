/// @file
/// Runs the files it is given, or every file of a folder it is given, the kept
/// corpus of the linear algebra's fuzz target, through the property the target
/// keeps (linalg_property.hpp), so a case the fuzzer found stays tested in
/// every build with LAPACK.
#include "linalg_property.hpp"
#include "replay_inputs.hpp"

#include <cstddef>
#include <cstdint>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <span>
#include <string> // NOLINT(misc-include-cleaner): path::string(), which IWYU names
#include <string_view>
#include <vector>

namespace {

/// Replay each file named on the command line, and each file of each
/// folder named there (replay_inputs.hpp).
/// @param argc The number of arguments.
/// @param argv The program's name, then the files and folders.
/// @return True when every input holds the property.
/// @throws std::bad_alloc when there is no memory for an input.
bool replay(int argc, char **argv) {
    bool good = true;
    // main's argv is the one place a pointer and a count meet, as raw/'s
    // Buffer is for memory; the span is built once, then indexed safely.
#if defined(__clang__)
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wunsafe-buffer-usage-in-container"
#endif
    const std::span<char *> arguments{argv, static_cast<std::size_t>(argc)};
#if defined(__clang__)
#pragma clang diagnostic pop
#endif
    const auto files = sq::fuzz::replay_inputs("replay_linalg", arguments.subspan(1), good);
    for (const auto &path : files) {
        // NOLINTNEXTLINE(bugprone-signed-bitwise): the standard's own flag type
        std::ifstream in{path, std::ios::binary};
        if (!in) {
            std::cerr << "replay_linalg: cannot read " << path.string() << "\n";
            good = false;
            continue;
        }
        const std::vector<std::uint8_t> bytes{std::istreambuf_iterator<char>{in}, {}};
        if (!sq::fuzz::linalg_holds(bytes)) {
            std::cerr << "replay_linalg: " << path.string()
                      << ": the linear algebra broke the property\n";
            good = false;
        }
    }
    sq::fuzz::say_replayed("replay_linalg", files.size());
    return good;
}

} // namespace

/// Replay the files, never letting an exception out of main.
/// @param argc The number of arguments.
/// @param argv The program's name, then the files and folders.
/// @return 0 when every input holds the property, 1 when one does not, a
///         file cannot be read or memory runs out.
int main(int argc, char **argv) {
    try {
        return replay(argc, argv) ? 0 : 1;
    } catch (const std::exception &error) {
        std::cerr << "replay_linalg: " << error.what() << "\n";
        return 1;
    }
}
