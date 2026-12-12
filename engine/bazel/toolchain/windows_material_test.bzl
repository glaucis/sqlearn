"""Unit tests of sq_windows_material (windows_material.bzl): Windows' part of
the tools' identity is MSVC's material alone, whatever else its PATH holds."""

load("@bazel_skylib//lib:unittest.bzl", "asserts", "unittest")
load(":windows_material.bzl", "sq_windows_material")

# A stand-in of @sq_msvc//:material: Visual Studio's version, cl's banner and
# vcvarsall.bat's environment, its PATH naming no CMake or Ninja.
_MSVC = """Visual Studio 18.0.0
Microsoft (R) C/C++ Optimizing Compiler Version 19.50.35717 for ARM64
PATH=C:\\\\VS\\\\VC\\\\Tools\\\\MSVC\\\\14.50\\\\bin\\\\Hostarm64\\\\arm64;C:\\\\Windows\\\\system32
"""

def _msvc_alone_impl(ctx):
    env = unittest.begin(ctx)
    asserts.equals(env, ["win-arm64", _MSVC.strip()], sq_windows_material("win-arm64", _MSVC))
    return unittest.end(env)

msvc_alone_test = unittest.make(_msvc_alone_impl)

def sq_windows_material_test_suite(name):
    """Declare the tests of sq_windows_material, each by its own name, and a suite of them.

    Args:
        name: The suite's name.
    """
    tests = {"windows_material_is_msvcs_alone_test": msvc_alone_test}
    for test_name, rule in tests.items():
        rule(name = test_name, size = "small")
    native.test_suite(
        name = name,
        tests = [":" + test_name for test_name in tests],
    )
