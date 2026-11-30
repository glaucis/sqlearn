/// @file
/// Where crash reports go, on each system: the one part of the crash group
/// that is the same everywhere.
#include "crash/handler.hpp"

#include <filesystem>
#include <optional>
#include <string_view>

namespace sq::crash {

std::optional<std::filesystem::path> report_directory(std::string_view home,
                                                      std::string_view xdg_state_home,
                                                      const std::filesystem::path &local_app_data,
                                                      System system) {
    namespace fs = std::filesystem;
    if (system == System::windows) {
        if (!local_app_data.is_absolute()) {
            return std::nullopt;
        }
        return local_app_data / "sqlearn" / "CrashReports";
    }
    if (system == System::macos) {
        if (home.empty()) {
            return std::nullopt;
        }
        return fs::path(home) / "Library" / "Logs" / "sqlearn";
    }
    if (!xdg_state_home.empty() && fs::path(xdg_state_home).is_absolute()) {
        return fs::path(xdg_state_home) / "sqlearn";
    }
    if (home.empty()) {
        return std::nullopt;
    }
    return fs::path(home) / ".local" / "state" / "sqlearn";
}

} // namespace sq::crash
