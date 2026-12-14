/// @file
/// A warning from sqlearn's C++ to Python's warnings.
#pragma once

#include "core/error.hpp"

#include <string>

namespace sq::bindings {

/// Issue a warning of sqlearn.errors, placed at the first frame outside
/// sqlearn's own files, as
/// `warnings.warn(message, <class>, skip_file_prefixes=PACKAGE_FILES)`
/// does. The GIL must be held. When the user's filters turn the warning into
/// an error, that error is raised.
/// @param kind Which warning class.
/// @param message The warning's text.
void warn(core::WarningKind kind, const std::string &message);

} // namespace sq::bindings
