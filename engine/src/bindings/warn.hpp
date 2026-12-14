/// @file
/// A warning from sqlearn's C++ to Python's warnings.
#pragma once

#include "core/error.hpp"

#include <string>

namespace sq::bindings {

/// Issue a warning of sqlearn.errors, placed as `warnings.warn` places one
/// from a Python function of sqlearn, whoever calls the engine: at the line of
/// the first Python frame whose file is outside sqlearn.errors.PACKAGE_FILES
/// (the user's call, even when a public function is bound straight to C++),
/// with that frame's module and `__warningregistry__`, so the user's filters
/// and the "default" and "once" actions behave as for any warning. With no such
/// frame it is placed at stacklevel 1. The GIL must be held. When the user's
/// filters turn the warning into an error, that error is raised.
/// @param kind Which warning class.
/// @param message The warning's text.
void warn(core::WarningKind kind, const std::string &message);

} // namespace sq::bindings
