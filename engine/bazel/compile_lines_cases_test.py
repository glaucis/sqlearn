"""The compile lines the C++ checks read (engine/bazel/compile_lines.py).

A translation unit's line is Bazel's own CppCompile action's: these cases
hold what `rewrite` changes of it. A group's headers, which Bazel's compile
reads from the group's `_virtual_includes` folder, are read at their source
paths, `-Iengine/src` put before the first such folder and the folder kept
after it; a folder whose headers lie in the package itself (the bench's
hardening modes) maps to the package; a folder of generated headers alone
is kept as it is; a folder it cannot place is refused with a `Fix:` line;
the layering check's arguments go; a line with no virtual folder passes
unchanged but for those drops. And `compiler` names the tool a wrapper of
ours runs.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import compile_lines
import pytest

OUT = "bazel-out/darwin_arm64-fastbuild-dev/bin"
CORE = f"{OUT}/engine/src/core/_virtual_includes/core"
RAW = f"{OUT}/engine/src/raw/_virtual_includes/raw"
BENCH = f"{OUT}/engine/bench/_virtual_includes/hardening_modes"

# Bazel's layering check (the package's `layering_check` feature), as the
# line of //engine/src/gram:gram carries it on macOS.
LAYERING = [
    "-Xclang",
    "-fmodule-map-file=external/+sq_apple_clang+sq_apple_clang/module.modulemap",
    "-Xclang",
    f"-fmodule-map-file={OUT}/engine/src/core/core.cppmap",
    "-fmodules-strict-decluse",
    "-Xclang",
    "-fmodule-name=//engine/src/gram:gram",
]

CORE_INPUTS = [
    f"{CORE}/core/error.hpp",
    f"{CORE}/core/expects.hpp",
    "engine/src/core/error.hpp",
    "engine/src/core/expects.hpp",
    "engine/src/gram/moments.cpp",
]


def _line(*includes: str) -> list[str]:
    """Return a compile line of moments.cpp with `includes`, then the layering."""
    return [
        "external/+sq_apple_clang+sq_apple_clang/bin/clang++",
        "-iquote",
        ".",
        *includes,
        "-std=c++23",
        "-c",
        "engine/src/gram/moments.cpp",
        "-o",
        f"{OUT}/engine/src/gram/_objs/gram/moments.o",
        *LAYERING,
    ]


def test_a_groups_virtual_folder_gets_its_source_root_before_it() -> None:
    """Core's headers are read at engine/src/core, the folder kept after."""
    out = compile_lines.rewrite(_line(f"-I{CORE}", f"-I{RAW}"), CORE_INPUTS)
    assert out[out.index(f"-I{CORE}") - 1] == "-Iengine/src"
    assert out.count("-Iengine/src") == 1
    assert out.index("-Iengine/src") < out.index(f"-I{RAW}")


def test_the_layering_arguments_go() -> None:
    """No module map, module name or strict declared use is left, nor their -Xclang."""
    out = compile_lines.rewrite(_line(f"-I{CORE}"), CORE_INPUTS)
    assert not [
        a for a in out if a.startswith(("-fmodule-map-file=", "-fmodule-name="))
    ]
    assert "-fmodules-strict-decluse" not in out
    assert "-Xclang" not in out


def test_a_line_with_no_virtual_folder_is_unchanged_but_for_the_drops() -> None:
    """Every other argument stays, in its order."""
    line = _line("-Iexternal/+new_local_repository+nanobench/src")
    out = compile_lines.rewrite(line, ["engine/src/gram/moments.cpp"])
    assert out == line[: -len(LAYERING)]


def test_a_package_include_root_maps_to_the_package() -> None:
    """The bench's hardening modes strip /engine/bench: their root is engine/bench."""
    inputs = [f"{BENCH}/hardening_ops.hpp", "engine/bench/hardening_ops.hpp"]
    out = compile_lines.rewrite(_line(f"-I{BENCH}"), inputs)
    assert out[out.index(f"-I{BENCH}") - 1] == "-Iengine/bench"


def test_a_twin_outside_the_folders_package_is_not_its_root() -> None:
    """A source of the same path in another package, listed first, is passed by.

    Core's error.hpp lies in engine/src/core, the folder's package: its root
    is engine/src, whatever else in the inputs ends as it does.
    """
    inputs = ["engine/tests/core/error.hpp", *CORE_INPUTS]
    out = compile_lines.rewrite(_line(f"-I{CORE}"), inputs)
    assert out[out.index(f"-I{CORE}") - 1] == "-Iengine/src"
    assert "-Iengine/tests" not in out


def test_a_folder_of_generated_headers_alone_is_kept_as_it_is() -> None:
    """Core's build_identity.hpp has no source: its folder is read as built."""
    folder = f"{OUT}/engine/src/core/_virtual_includes/build_identity"
    inputs = [f"{folder}/core/build_identity.hpp", "engine/src/core/version.cpp"]
    line = _line(f"-I{folder}")
    assert compile_lines.rewrite(line, inputs) == line[: -len(LAYERING)]


def test_a_virtual_folder_it_cannot_place_is_refused() -> None:
    """A header of the folder whose source lies at no path the folder maps to."""
    folder = f"{OUT}/engine/src/core/_virtual_includes/core"
    inputs = [f"{folder}/prefixed/core/error.hpp", "engine/src/core/error.hpp"]
    with pytest.raises(compile_lines.UnplacedError) as raised:
        compile_lines.rewrite(_line(f"-I{folder}"), inputs)
    assert folder in str(raised.value) and "Fix:" in str(raised.value)


def test_a_root_makes_every_include_folder_and_the_source_absolute() -> None:
    """With the execution root given, the -I and -iquote folders lie under it.

    So does the source: a header found beside a relative source is named
    relative, and HeaderFilterRegex (`.*/engine/...`) never matches it.
    """
    root = "/x/execroot"
    out = compile_lines.rewrite(_line(f"-I{CORE}"), CORE_INPUTS, root=root)
    assert f"-I{root}/engine/src" in out
    assert f"-I{root}/{CORE}" in out
    assert out[out.index("-iquote") + 1] == root
    assert out[out.index("-c") + 1] == f"{root}/engine/src/gram/moments.cpp"


def test_a_header_read_at_its_virtual_path_is_named() -> None:
    """Of the headers a compile read, those of a virtual folder with a source."""
    read = [
        f"{CORE}/core/error.hpp",
        "engine/src/core/expects.hpp",
        f"{OUT}/engine/src/core/_virtual_includes/build_identity/core/build_identity.hpp",
    ]
    inputs = [*CORE_INPUTS, read[2]]
    assert compile_lines.read_virtually(read, inputs) == [f"{CORE}/core/error.hpp"]


def test_the_command_refuses_with_its_fix_line(tmp_path: Path) -> None:
    """`compile_lines.py rewrite` exits 1 on a folder it cannot place."""
    line = tmp_path / "line.json"
    folder = f"{OUT}/engine/src/core/_virtual_includes/core"
    line.write_text(
        json.dumps(
            {
                "arguments": _line(f"-I{folder}"),
                "inputs": [
                    f"{folder}/prefixed/core/error.hpp",
                    "engine/src/core/error.hpp",
                ],
            }
        )
    )
    done = subprocess.run(
        [sys.executable, str(Path(str(compile_lines.__file__))), "rewrite", str(line)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert "Fix:" in done.stderr


def test_the_compiler_a_wrapper_runs_is_named(tmp_path: Path) -> None:
    """A wrapper of ours (engine/bazel/toolchain/wrapper.sh) names its tool."""
    wrapper = tmp_path / "clang++"
    wrapper.write_text('#!/bin/sh\nset -u\n        exec "/opt/x/bin/clang++" "$@"\n')
    assert compile_lines.compiler(wrapper) == "/opt/x/bin/clang++"
    other = tmp_path / "cc"
    other.write_text('#!/bin/sh\nexec cc "$@"\n')
    assert compile_lines.compiler(other) == str(other)


if __name__ == "__main__":
    basetemp = Path(os.environ["TEST_TMPDIR"]) / "pytest"
    sys.exit(
        pytest.main(
            [__file__, "-p", "no:cacheprovider", "-q", "--basetemp", str(basetemp)]
        )
    )
