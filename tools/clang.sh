#!/usr/bin/env bash
# Linux with pixi's Clang for everything, on libstdc++:
#   bash tools/clang.sh <conda|system> <sanitize|tests|wheel>
# conda: its settings on, so its libstdc++ 16 and glibc 2.28, all from the lock.
# system: its settings off, so Ubuntu's libstdc++ and glibc.
set -uo pipefail
kind=$1
job=$2
top=$PWD
work=$RUNNER_TEMP/probe
env_dir=$top/tools/.pixi/envs/default
mkdir -p "$work/bin"
sum=$work/summary
: > "$sum"
failed=0
note() { echo "$*" | tee -a "$sum"; }
step() { # name, command...
    local name=$1 s=$SECONDS code=0
    shift
    echo "::group::$name"
    "$@" > "$work/$name.log" 2>&1 || code=$?
    if [ "$code" -ne 0 ]; then
        failed=1
        grep -nE "error|Error|undefined reference|cannot find|FAILED|\*\*\*|^E  " "$work/$name.log" | head -n 40
    fi
    tail -n 25 "$work/$name.log"
    echo "::endgroup::"
    note "$name exit=$code $((SECONDS - s))s"
    return "$code"
}
case "$(uname -m)" in
    x86_64) build=x86_64 sha=e3c34f16cb634d5f20ffd4aa60a2844b3cacbdb16b0566c2dfe1d89619f13cab ;;
    *) build=aarch64 sha=053b714663e5721d1362290279d66df98d3389f07cc4bb2782a9afa5a94d7ab3 ;;
esac
curl -fsSL -o "$work/pixi.tgz" "https://github.com/prefix-dev/pixi/releases/download/v0.85.0/pixi-$build-unknown-linux-musl.tar.gz" || exit 1
echo "$sha  $work/pixi.tgz" | sha256sum --check || exit 1
tar -xzf "$work/pixi.tgz" -C "$work" || exit 1
"$work/pixi" install --locked --no-progress --manifest-path tools/pixi.toml || exit 1
for t in cmake ctest ninja ccache; do ln -sf "$env_dir/bin/$t" "$work/bin/$t"; done
export PATH="$work/bin:$PATH" SQ_LLVM_ROOT=$env_dir
export CC=$env_dir/bin/clang CXX=$env_dir/bin/clang++

if [ "$kind" = conda ]; then
    compile="" link="-pthread -Wl,-rpath,$env_dir/lib"
else
    compile="--no-default-config --sysroot=/" link="-pthread --no-default-config --sysroot=/ --ld-path=/usr/bin/ld"
fi
# The wheel carries libstdc++ inside itself, as manylinux's GCC does in part.
if [ "$job" = wheel ]; then link="$link -static-libstdc++ -static-libgcc"; fi
python3 - "$compile" "$link" << 'P'
import re
import sys
from pathlib import Path

compile, link = sys.argv[1:]
p = Path("engine/cmake/toolchain-llvm.cmake")
s = p.read_text()
a = s.index("  # On Linux clang takes libstdc++ unless told")
b = s.index("endif()\nset(SQ_LLVM_LIBCXX_FLAGS")
s = s[:a] + f'''  set(CMAKE_C_FLAGS_INIT "{compile}")
  set(CMAKE_CXX_FLAGS_INIT "{compile}")
''' + s[b:]
s = re.sub(r'set\(SQ_LLVM_LIBCXX_FLAGS "[^\n]*\n', f'set(SQ_LLVM_LIBCXX_FLAGS "{link}")\n', s)
p.write_text(s)
P
git diff -U0 engine | grep '^[+-]'
export CMAKE_TOOLCHAIN_FILE=$top/engine/cmake/toolchain-llvm.cmake
note "$kind: $("$CXX" --version | head -n 1); $(getconf GNU_LIBC_VERSION)"
for h in expected print flat_map mdspan generator; do
    printf '#include <%s>\nint main() {}\n' "$h" > "$work/h.cpp"
    # shellcheck disable=SC2086
    if "$CXX" $compile -std=c++23 "$work/h.cpp" $link -o "$work/h" 2> /dev/null; then note "<$h>: there"; else note "<$h>: missing"; fi
done

case "$job" in
    sanitize)
        cd engine || exit 1
        for p in llvm-dev dev release tsan lsan tysan fuzzing coverage; do
            step "$p-configure" cmake --preset "$p" -DSQ_HEADERS_ALONE_BINDINGS=OFF -DCMAKE_TOOLCHAIN_FILE="$CMAKE_TOOLCHAIN_FILE" &&
                step "$p-build" cmake --build --preset "$p" --parallel &&
                step "$p-ctest" ctest --preset "$p"
            note "  $p: $(grep -E 'tests passed|tests failed' "$work/$p-ctest.log" 2>/dev/null); canaries: $(grep -oE 'canary\.[a-z]+ \.+ +[A-Za-z*]+' "$work/$p-ctest.log" 2>/dev/null | tr -s '. ' | tr '\n' ';')"
        done
        ;;
    tests)
        step sync just build local module
        step engine just preset=release test local engine
        step sanitize just test local sanitize
        step python just test local python
        note "$(grep -E '^(FAILED|ERROR)|[0-9]+ (passed|failed)' "$work/python.log" | cut -c1-260)"
        ;;
    wheel)
        step wheel uv build --wheel --no-config --out-dir "$work/dist"
        w=$(find "$work/dist" -name '*.whl' -print -quit)
        note "wheel: $(basename "${w:-none}") $(du -h "$w" 2>/dev/null | cut -f 1)"
        mkdir -p "$work/un" && unzip -q -o "$w" -d "$work/un"
        so=$(find "$work/un" -name '_duckdb*.so' -print -quit)
        note "needs: $(readelf -d "$so" | grep NEEDED | grep -oE '\[.*\]' | tr '\n' ' ')"
        note "newest GLIBC: $(objdump -T "$so" | grep -oE 'GLIBC_[0-9.]+' | sort -uV | tail -n 1); GLIBCXX wanted: $(objdump -T "$so" | grep UND | grep -oE 'GLIBCXX_[0-9.]+' | sort -uV | tail -n 1)"
        step auditwheel uvx --from auditwheel==6.7.0 auditwheel show "$w" || step auditwheel-any uvx auditwheel show "$w"
        note "$(tail -n 12 "$work"/auditwheel*.log | tr '\n' ' ' | cut -c1-500)"
        cat > "$work/try.py" << 'P'
import duckdb

con = duckdb.connect()
print(con.execute("SELECT sum(x * 1.5) FROM range(1000000) t(x)").fetchone())
try:
    con.execute("SELECT no_such_column")
except duckdb.Error as error:
    print("an exception crossed:", type(error).__name__)
import sqlearn
from sqlearn import _native

print("sqlearn", getattr(sqlearn, "__version__", "imported"), [n for n in dir(_native) if n[0] != "_"][:4])
P
        for image in "manylinux_2_28_$(uname -m)" "manylinux_2_34_$(uname -m)"; do
            step "$image" docker run --rm -v "$work:/w" "quay.io/pypa/$image" bash -c 'PYTHONPATH=/w/un /opt/python/cp312-cp312/bin/python /w/try.py'
            note "  $(tail -n 5 "$work/$image.log" | tr '\n' ' ')"
        done
        ;;
esac
echo
echo "==== $kind $job on $(uname -m)"
cat "$sum"
{ echo "### $kind $job on $(uname -m)"; echo '```'; cat "$sum"; echo '```'; } >> "$GITHUB_STEP_SUMMARY"
exit "$failed"
