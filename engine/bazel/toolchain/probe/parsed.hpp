// The toolchains' probe of a header parsed alone
// (engine/bazel/toolchain/probe/BUILD.bazel, hello_objects): it compiles by
// itself, as every header of a package with parse_headers must.
#pragma once

int probe_greeting();
