"""Windows' part of the tools' identity (identity.bzl): the place and MSVC's
material (@sq_msvc//:material: Visual Studio's version, cl's banner and the
environment vcvarsall.bat gave the toolchain), and nothing else. CMake and
Ninja are not in it: no action of the build runs them on Windows since part 5
of the build loop (ADR 0093), so a moved CMake reruns nothing.

- `sq_windows_material(place, msvc)`: the material's lines.
"""

def sq_windows_material(place, msvc):
    """Return Windows' material of the tools' identity.

    Args:
        place: pixi's name of the place (win-64, win-arm64).
        msvc: @sq_msvc//:material's text.

    Returns:
        The material's lines: the place, then MSVC's material.
    """
    return [place, msvc.strip()]
