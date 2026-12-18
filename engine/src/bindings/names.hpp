/// @file
/// The column names a user gives, as group::column_names reads them.
#pragma once

#include "group/group.hpp"

#include <nanobind/nanobind.h>

namespace sq::bindings {

/// Return a value as group::column_names reads it: a str, any
/// `collections.abc.Sequence` (each item a str, or nothing for the first that
/// is not), or anything else. The GIL must be held.
/// @param cols The value.
/// @return Its classification.
/// @throws core::UserError When a name's text UTF-8 cannot hold.
[[nodiscard]] group::NamesGiven names_given(nanobind::handle cols);

} // namespace sq::bindings
