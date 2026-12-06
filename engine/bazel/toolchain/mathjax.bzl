"""@sq_mathjax: MathJax 4 and its font, for the docs (//:docs_test), from the
npm registry (docs/specs/bazel.md; Bazel's form of just/fetch.just's
_fetch-mathjax, which part 7 retires).

The two tarballs are downloaded once into Bazel's repository cache
(docs/architecture/stores.md), each checked against its sha512 `integrity`
below: a tarball whose bytes differ is refused, and nothing is laid out.
Each is unpacked whole under `npm/<name>/`, the names the recipe gives them
(`mathjax`, `font`), and what the docs read is copied under `mathjax/` as
the recipe's copy lines lay out docs/_static/mathjax/: `tex-chtml.js` and
`LICENSE`; MathJax's `input/`, `ui/` and `a11y/` whole; the font's `chtml/`
under `fonts/mathjax-newcm-font/`. The recipe's `.pinned` stamp is not
written: the repository is made again when a pin here moves.

The pins are just/fetch.just's: //engine/bazel/tests:mathjax_pins_test holds
them equal, and //engine/bazel/tests:mathjax_layout_test holds `mathjax/` to
the recipe's copy lines, until part 7 deletes that recipe.
"""

# MathJax's release, and the sha512 integrity of each tarball
# (just/fetch.just's mathjax_version, mathjax_integrity and font_integrity).
MATHJAX_VERSION = "4.1.3"
MATHJAX_INTEGRITY = "sha512-BN/8Pkgn7G1pIDYJqd9md+JHsE/jydSYbyOZnSdSA0WziuVO8mRxdYiWFumkVVly/8U+hm9DpIIoWuvySverzw=="
FONT_INTEGRITY = "sha512-gzAB3dFHilHX1l5x2xUqRL+1jDQt3Fyza1DkEMVXWC4E8SvsGdlgEza47HYi2WhVcgfkvf4zgUGzuhbq3Pjlew=="

_REGISTRY = "https://registry.npmjs.org"

# Each package: the recipe's name for it, its npm name, its tarball's name
# and its integrity.
_PACKAGES = [
    ("mathjax", "mathjax", "mathjax", MATHJAX_INTEGRITY),
    ("font", "@mathjax/mathjax-newcm-font", "mathjax-newcm-font", FONT_INTEGRITY),
]

# The recipe's copy lines: (folders?, sources under npm/, target under
# mathjax/).
_COPIES = [
    (False, ["mathjax/tex-chtml.js", "mathjax/LICENSE"], ""),
    (True, ["mathjax/input", "mathjax/ui", "mathjax/a11y"], ""),
    (True, ["font/chtml"], "fonts/mathjax-newcm-font"),
]

_FIX = "look at the registry's answer; the pins move with just/fetch.just's, in one commit"

_BUILD = """# Written by engine/bazel/toolchain/mathjax.bzl: MathJax {version}.
package(default_visibility = ["//visibility:public"])

exports_files(["mathjax/tex-chtml.js"])

# What the docs read at docs/_static/mathjax/ (//:mathjax).
filegroup(
    name = "files",
    srcs = glob(["mathjax/**"]),
)

# The two packages, whole, as unpacked (//engine/bazel/tests:mathjax_layout_test).
filegroup(
    name = "npm",
    srcs = glob(["npm/**"]),
)
"""

def _run(rctx, command, what):
    done = rctx.execute(command, timeout = 120)
    if done.return_code != 0:
        fail("{} failed: {}\nFix: {}".format(what, done.stderr.strip(), _FIX))

def _mathjax_impl(rctx):
    for name, package, tarball, integrity in _PACKAGES:
        rctx.download_and_extract(
            url = "{}/{}/-/{}-{}.tgz".format(_REGISTRY, package, tarball, MATHJAX_VERSION),
            output = "npm/" + name,
            integrity = integrity,
            type = "tar.gz",
            strip_prefix = "package",
        )
    if not rctx.path("npm/mathjax/tex-chtml.js").exists or not rctx.path("npm/font/chtml/woff2").exists:
        fail("MathJax {}'s packages lack tex-chtml.js or the font's chtml/woff2/.\nFix: {}".format(MATHJAX_VERSION, _FIX))
    for folders, sources, target in _COPIES:
        place = "mathjax/" + target if target else "mathjax"
        _run(rctx, ["mkdir", "-p", place], "mkdir " + place)
        _run(
            rctx,
            ["cp"] + (["-R"] if folders else []) + ["npm/" + s for s in sources] + [place + "/"],
            "copying " + ", ".join(sources),
        )
    rctx.file("BUILD.bazel", _BUILD.format(version = MATHJAX_VERSION))

sq_mathjax = repository_rule(
    implementation = _mathjax_impl,
    doc = "MathJax and its font from npm, at just/fetch.just's pins, laid out as docs/_static/mathjax/.",
)
