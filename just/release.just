# release: the checks and the files of a release, called by the release job.
#
#   just release check-tag <tag>               refuse a tag that is not a release
#   just release check-assets <tag> <folder>   refuse wheels that do not match it
#   just release check-ref <tag> <ref>         refuse a run that is not on the tag
#   just release version                       the version a build here is stamped with
#   just release assets <wheel> <map> <out>    the crash report's map, beside a wheel
#
# A release is a major or minor version, vX.Y.0. A tag is a workflow's input, so
# it is passed as an argument and never pasted into a script's text. They
# remember nothing and read no option.

# What a release needs: check-tag, check-ref, check-assets, version, assets
[group('runner')]
[positional-arguments]
release what *args:
    @what=$1; shift; just --justfile '{{ justfile() }}' --working-directory "$PWD" "_release-$what" "$@"

# Refuse a tag that is not a release: a release is a major or minor version tag,
# vX.Y.0, and a patch runs no release tier (spec §3.4)
# The tag is the script's argument ($1), never pasted into its text: a tag is
# the workflow's input.
# Refuse a tag that is not a release
[private]
[positional-arguments]
_release-check-tag tag:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ ! "$1" =~ ^v[0-9]+\.[0-9]+\.0$ ]]; then
        printf '%s\n' "'$1' is not a release: a release is a major or minor version tag, vX.Y.0 (spec §3.4)."
        echo "Fix: start the release workflow with a tag such as v1.0.0, or with none"
        exit 1
    fi

# Refuse a run that was not started on its tag: check-assets would too, hours later
[private]
[positional-arguments]
_release-check-ref tag ref:
    #!/usr/bin/env bash
    set -euo pipefail
    if [ "$2" != "refs/tags/$1" ]; then
        printf '%s\n' "The run is on $2, not on the tag $1."
        printf '%s\n' "Fix: start the release workflow on the tag itself (Use workflow from: $1)"
        exit 1
    fi

# Refuse to attach `assets` to the release `tag` unless the tag is a release,
# this checkout is the tag's own commit, and every wheel there (at least one) is
# the tag's version: the release workflow builds whatever ref it was started on
# Refuse wheels that do not match the tag
[private]
[positional-arguments]
_release-check-assets tag assets:
    #!/usr/bin/env bash
    set -euo pipefail
    just --justfile '{{ justfile() }}' release check-tag "$1"
    tagged=$(git rev-parse --verify --quiet "$1^{commit}" || true)
    here=$(git rev-parse HEAD)
    if [ "$tagged" != "$here" ]; then
        printf '%s\n' "The run built $here, and the tag $1 is ${tagged:-nowhere here}: its wheels are not the release's."
        printf '%s\n' "Fix: push the tag, then start the release workflow on the tag itself (Use workflow from: $1)"
        exit 1
    fi
    version="${1#v}"
    found=0
    for wheel in "$2"/*.whl; do
        [ -e "$wheel" ] || continue
        found=1
        name=$(basename "$wheel")
        if [[ "$name" != "sqlearn-$version-"* ]]; then
            printf '%s\n' "$name is not sqlearn $version."
            echo "Fix: start the release workflow on the tag itself, so every wheel is built from it"
            exit 1
        fi
    done
    if [ "$found" -eq 0 ]; then
        printf '%s\n' "$2 holds no wheel."
        echo "Fix: let the wheels job finish on every platform first"
        exit 1
    fi

# Print setuptools-scm's version of this checkout, from the build group of
# .venv (pyproject.toml's, the one the backend reads), which the release's
# wheels are stamped with: bazel.yml passes it as --//engine:version (part 7b's
# ruling 19). Refused unless it is a version by PEP 440, so a stray line of
# the tool's never reaches a flag.
# Print the version a build here is stamped with
[private]
_release-version:
    #!/usr/bin/env bash
    set -euo pipefail
    version=$(uv run --locked --only-group build python -m setuptools_scm)
    pep440='^[0-9]+(\.[0-9]+)*((a|b|rc)[0-9]+)?(\.post[0-9]+)?(\.dev[0-9]+)?(\+[a-z0-9]+(\.[a-z0-9]+)*)?$'
    if [[ ! "$version" =~ $pep440 ]]; then
        printf '%s\n' "setuptools-scm gave '$version', which is not a version by PEP 440."
        echo "Fix: run uv run --locked --only-group build python -m setuptools_scm and read what it prints"
        exit 1
    fi
    printf '%s\n' "$version"

# Copy Bazel's linker map of the module (//engine/module:_duckdb.map, copied
# out beside the wheel by bazel.yml) beside a release wheel as
# sqlearn-<version>-<platform>.map, with its build line in .map.build, for just
# crash-report --map (validation/_wheel.py, which refuses another map)
# Copy the module's linker map beside a release wheel
[private]
[positional-arguments]
_release-assets wheel map out:
    uv run --no-project python -m validation._wheel --assets "$@"
