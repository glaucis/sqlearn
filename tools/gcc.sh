#!/usr/bin/env bash
# Linux with GCC alone: `bash tools/gcc.sh <sanitize|tests>`. Nothing of LLVM is
# installed, and what the image has is taken off the PATH first. Every step runs
# even when an earlier one failed.
set -uo pipefail
job=$1
top=$PWD
work=$RUNNER_TEMP/probe
mkdir -p "$work/bin" "$work/san"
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
        grep -nE "error|Error|undefined reference|FAILED|\*\*\*|^E  " "$work/$name.log" | head -n 60
    fi
    tail -n 40 "$work/$name.log"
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
for t in cmake ctest ninja ccache; do ln -sf "$top/tools/.pixi/envs/default/bin/$t" "$work/bin/$t"; done
export PATH="$work/bin:$PATH"

# No clang anywhere a check could find one: the image's, and pixi's own.
for f in /usr/bin/clang* /usr/bin/llvm-* /usr/lib/llvm-*; do
    if [ -e "$f" ]; then sudo rm -rf "$f"; fi
done
if [ "$job" = texttool ]; then
    # pixi's clang as a text tool: the lexer and clang-format, off the PATH.
    export SQ_LLVM_ROOT=$top/tools/.pixi/envs/default
else
    rm -f "$top"/tools/.pixi/envs/default/bin/*clang*
    export SQ_LLVM_ROOT=/nowhere
fi
note "clang: $(command -v clang clang++ 2>/dev/null || echo none); CXX=${CXX:-unset}: $("${CXX:-c++}" --version | head -n 1)"
note "cmake $(cmake --version | head -n 1); $(getconf GNU_LIBC_VERSION)"

if [ "$job" = sanitize ]; then
    # The guard names Apple clang's lack of a leak sanitizer; GCC has one here.
    sed -i 's/SQ_FLAVOR MATCHES "^(lsan|tysan|fuzzing|coverage|mutate)\$"/SQ_FLAVOR MATCHES "^(tysan|fuzzing|coverage|mutate)$"/' engine/cmake/hardening.cmake
    git diff -U0 engine/cmake | grep '^[+-]'
    cd engine || exit 1
    for p in dev tsan lsan; do
        if [ "$p" = lsan ]; then
            # The preset names LLVM's toolchain file: the same settings without it.
            step "$p-configure" cmake -S . -B build/lsan -G Ninja -DSQ_ENGINE_ONLY=ON -DSQ_BUILD_TESTS=ON -DSQ_FLAVOR=lsan -DCMAKE_BUILD_TYPE=Debug
        else
            step "$p-configure" cmake --preset "$p"
        fi && step "$p-build" cmake --build "build/$p" --parallel &&
            step "$p-ctest" ctest --test-dir "build/$p" --output-on-failure
        note "  $p: $(grep -E 'tests passed|tests failed' "$work/$p-ctest.log" 2>/dev/null); canaries: $(grep -oE 'canary\.[a-z]+ \.+ +[A-Za-z*]+' "$work/$p-ctest.log" 2>/dev/null | tr -s '.' | tr '\n' ' ')"
    done
    cd "$work/san" || exit 1
    echo 'int main() { int *p = new int[4]; delete[] p; volatile int x = p[1]; return x; }' > address.cpp
    echo 'int main(int c, char **) { volatile int x = 2147483647; x = x + c; return 0; }' > undefined.cpp
    printf '#include <thread>\nint g;\nint main() { std::thread a([] { g++; }), b([] { g++; }); a.join(); b.join(); }\n' > thread.cpp
    printf '#include <cstdlib>\n__attribute__((noinline)) void f() { volatile char *p = (char *)malloc(99); (void)p; }\nint main() { f(); char z[4096]; for (volatile char &c : z) c = 0; return 0; }\n' > leak.cpp
    cp leak.cpp addressleak.cpp
    printf '#include <thread>\n#include <vector>\nint main() { std::vector<int> v(9); std::thread t([&] { v[0] = 1; }); t.join(); return 0; }\n' > ok.cpp
    for s in address undefined thread leak addressleak; do
        flag=${s/addressleak/address}
        "$CXX" -std=c++23 -g -O0 -fsanitize="$flag" -fno-sanitize-recover=undefined "$s.cpp" -o "bad-$s" > "bad-$s.build" 2>&1
        b=$?
        timeout 60 "./bad-$s" > "bad-$s.out" 2>&1
        r=$?
        "$CXX" -std=c++23 -g -O0 -fsanitize="$flag" ok.cpp -o "ok-$s" >> "bad-$s.build" 2>&1
        k=$?
        timeout 60 "./ok-$s" > "ok-$s.out" 2>&1
        kr=$?
        note "$s: fault build=$b exit=$r; clean build=$k exit=$kr; $(grep -m 1 -oE 'SUMMARY: .{0,60}|runtime error: .{0,40}' "bad-$s.out") $(grep -m 1 error "bad-$s.build")"
    done
    # The library headers the spec counts on "on every compiler".
    for h in expected print flat_map mdspan generator; do
        printf '#include <%s>\nint main() {}\n' "$h" > "h_$h.cpp"
        if "$CXX" -std=c++23 "h_$h.cpp" -o "h_$h" 2> /dev/null; then note "<$h>: there"; else note "<$h>: missing"; fi
    done
    printf 'struct S { int v; int get(this S const &s) { return s.v; } };\nint main() { return S{0}.get(); }\n' > this.cpp
    if "$CXX" -std=c++23 this.cpp -o this 2> /dev/null; then note "deducing this: there"; else note "deducing this: missing"; fi
    # The image the wheels are built in.
    step manylinux docker run --rm "quay.io/pypa/manylinux_2_28_$(uname -m)" bash -c 'g++ --version | head -n 1; find / -name "libasan.so*" -o -name "liblsan.so*" -o -name "libtsan.so*" 2>/dev/null | head; printf "#include <flat_map>\nint main(){}\n" > /tmp/a.cpp; g++ -std=c++23 /tmp/a.cpp -o /tmp/a && echo flat_map there || echo flat_map missing; printf "#include <mdspan>\nint main(){}\n" > /tmp/b.cpp; g++ -std=c++23 /tmp/b.cpp -o /tmp/b && echo mdspan there || echo mdspan missing; dnf -q list available "gcc-toolset-14-lib*san-devel" "gcc-toolset-16-gcc-c++" 2>/dev/null'
    note "$(grep -E 'g\+\+|there|missing|lib.san|gcc-toolset' "$work/manylinux.log" | head -n 14)"
else
    # What a whole run of a Linux machine runs, without LLVM.
    cd "$top" || exit 1
    step sync just build local module
    step lockfile just check local lockfile
    step engine just preset=release test local engine
    step python just test local python
    note "$(grep -E '^(FAILED|ERROR)|[0-9]+ (passed|failed)' "$work/python.log" | cut -c1-260)"
    note "$(grep -E '^SKIPPED.*([Ll][Ll][Vv][Mm]|clang)' "$work/python.log" | cut -c1-200 | head -n 20)"
fi
echo
echo "==== $job on $(uname -m)"
cat "$sum"
{ echo "### $job on $(uname -m)"; echo '```'; cat "$sum"; echo '```'; } >> "$GITHUB_STEP_SUMMARY"
exit "$failed"
