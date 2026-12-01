#!/usr/bin/env bash
# The probe of the locked tools on Linux: `bash tools/probe.sh <variant>`.
#   apt        apt.llvm.org's LLVM 23, as the runners have it today: the baseline
#   conda      pixi's LLVM, with conda-forge's libc++ where it has one
#   aptcxx     pixi's LLVM, apt.llvm.org's libc++ 23
#   archcxx    pixi's LLVM, the libc++ of LLVM's own 23.1.6 archive
#   official   LLVM's own 23.1.6 archive, whole
# Every step runs even when an earlier one failed. The last line of each is its
# exit code; the table at the end holds them all.
set -uo pipefail
variant=$1
arch=$(uname -m)
work=$RUNNER_TEMP/probe
mkdir -p "$work"
sum=$work/summary
: > "$sum"
top=$PWD
failed=0
note() { echo "$*" | tee -a "$sum"; }
step() { # name, command...
    local name=$1 s=$SECONDS code=0
    shift
    echo "::group::$name"
    "$@" > "$work/$name.log" 2>&1 || code=$?
    tail -n 15 "$work/$name.log"
    if [ "$code" -ne 0 ]; then
        failed=1
        grep -nE "error|undefined|cannot find|FAILED|\*\*\*" "$work/$name.log" | head -n 25
    fi
    echo "::endgroup::"
    note "$name exit=$code $((SECONDS - s))s"
    return "$code"
}
checked() { # sha256, file
    echo "$1  $2" | sha256sum --check
}

get_pixi() {
    local build sha
    case "$arch" in
        x86_64) build=x86_64 sha=e3c34f16cb634d5f20ffd4aa60a2844b3cacbdb16b0566c2dfe1d89619f13cab ;;
        aarch64) build=aarch64 sha=053b714663e5721d1362290279d66df98d3389f07cc4bb2782a9afa5a94d7ab3 ;;
        *) return 1 ;;
    esac
    curl -fsSL -o "$work/pixi.tgz" "https://github.com/prefix-dev/pixi/releases/download/v0.85.0/pixi-$build-unknown-linux-musl.tar.gz" &&
        checked "$sha" "$work/pixi.tgz" && tar -xzf "$work/pixi.tgz" -C "$work" &&
        "$work/pixi" install --locked --no-progress --manifest-path tools/pixi.toml
}
get_archive() { # the whole of LLVM's own archive, or the parts named
    local name sha
    case "$arch" in
        x86_64) name=LLVM-23.1.6-Linux-X64.tar.zst sha=59e14234f145927f982b50627e8bafaf2fca50151b7d973d6a0b40796ddcfe9a ;;
        aarch64) name=LLVM-23.1.6-Linux-ARM64.tar.zst sha=be9ce7840a8f5273cb22305cc6227f737f05735d84df889dad0e123660902698 ;;
        *) return 1 ;;
    esac
    curl -fsSL -o "$work/llvm.tzst" "https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.6/$name" &&
        checked "$sha" "$work/llvm.tzst" && mkdir -p "$work/llvm" &&
        tar -I "zstd -d --long=30" -xf "$work/llvm.tzst" -C "$work/llvm" --strip-components=1 "$@"
}

env_dir=$top/tools/.pixi/envs/default
root=""
cxx_include=""
cxx_lib=""
case "$variant" in
    apt)
        root=/usr/lib/llvm-23
        ;;
    conda | aptcxx | archcxx)
        step pixi get_pixi
        root=$env_dir
        mkdir -p "$work/bin"
        for t in cmake ctest ninja; do ln -sf "$env_dir/bin/$t" "$work/bin/$t"; done
        export PATH="$work/bin:$PATH"
        ;;
    official | slim)
        step pixi get_pixi
        mkdir -p "$work/bin"
        for t in cmake ctest ninja; do ln -sf "$env_dir/bin/$t" "$work/bin/$t"; done
        export PATH="$work/bin:$PATH"
        if [ "$variant" = slim ]; then
            step archive get_archive --wildcards '*/bin/clang' '*/bin/clang++' '*/bin/clang-23' '*/bin/clang-tidy' '*/bin/run-clang-tidy' '*/bin/clang-format' '*/bin/llvm-symbolizer' '*/bin/llvm-ar' '*/bin/llvm-ranlib' '*/bin/lld' '*/bin/ld.lld' '*/bin/clang-scan-deps' '*/lib/clang/*' '*/include/c++/*' '*/include/*-linux-gnu/c++/*' '*/lib/*-linux-gnu/lib*'
        else
            step archive get_archive
        fi
        root=$work/llvm
        cxx_lib=$(dirname "$(find "$work/llvm/lib" -name 'libc++.so' -print -quit)")
        ;;
esac
case "$variant" in
    aptcxx)
        cxx_include=/usr/lib/llvm-23/include/c++/v1
        cxx_lib=/usr/lib/llvm-23/lib
        ;;
    archcxx)
        step archive get_archive --wildcards '*/include/*c++/v1/*' '*/include/c++/*' '*/lib/*/libc++*' '*/lib/*/libunwind*' '*/lib/libc++*'
        cxx_include=$work/llvm/include/c++/v1
        cxx_lib=$(dirname "$(find "$work/llvm/lib" -name 'libc++.so' -print -quit)")
        ;;
esac
export SQ_LLVM_ROOT=$root
note "variant $variant on $arch; root $root; libc++ ${cxx_lib:-of the root}"
"$root/bin/clang++" --version | tee -a "$sum"
cmake --version | head -n 1 | tee -a "$sum"
note "cmake: $(command -v cmake); libc++ found: $(find "${cxx_lib:-$root/lib}" -maxdepth 1 -name 'libc++*' 2>/dev/null | tr '\n' ' ')"
note "runtimes: $(find "$root/lib/clang" -name '*san*.a' 2>/dev/null | sed 's|.*/||' | tr '\n' ' ')"

# The flags libc++ needs when it is not the LLVM's own.
extra=""
if [ -n "$cxx_include" ]; then
    # The system's own headers, glibc and linker: a libc++ that is not conda's
    # is built for them, not for the glibc 2.28 conda's settings name.
    extra="--no-default-config --sysroot=/ --ld-path=/usr/bin/ld -stdlib++-isystem $cxx_include"
    target_include=$(find "$work/llvm/include" /usr/lib/llvm-23/include -path '*linux-gnu/c++/v1' -type d -print -quit 2>/dev/null)
    if [ -n "$target_include" ]; then extra="$extra -isystem $target_include"; fi
fi
if [ -n "$cxx_lib" ]; then
    sed -i "s|set(SQ_LLVM_LIBCXX_DIR \"\${SQ_LLVM_ROOT}/lib\")|set(SQ_LLVM_LIBCXX_DIR \"$cxx_lib\")|" engine/cmake/toolchain-llvm.cmake
fi
if [ -n "$extra" ]; then
    compile=${extra/--ld-path=\/usr\/bin\/ld /}
    sed -i "s|set(CMAKE_CXX_FLAGS_INIT \"-stdlib=libc++\")|set(CMAKE_CXX_FLAGS_INIT \"$compile\")\n  set(CMAKE_C_FLAGS_INIT \"--no-default-config --sysroot=/\")|" engine/cmake/toolchain-llvm.cmake
    sed -i "s|set(SQ_LLVM_LIBCXX_FLAGS \"|set(SQ_LLVM_LIBCXX_FLAGS \"-stdlib=libc++ --ld-path=/usr/bin/ld |" engine/cmake/toolchain-llvm.cmake
fi
git diff -U0 engine/cmake/toolchain-llvm.cmake | grep '^[+-]'

# 1. The presets: what test sanitize builds with LLVM (lsan), the analysis's
# llvm-dev, and tsan, which GCC builds on Linux today.
cd engine || exit 1
toolchain=$PWD/cmake/toolchain-llvm.cmake
for p in llvm-dev lsan tsan; do
    flags=(-DSQ_HEADERS_ALONE_BINDINGS=OFF)
    if [ "$p" = tsan ]; then flags+=("-DCMAKE_TOOLCHAIN_FILE=$toolchain"); fi
    step "$p-configure" cmake --preset "$p" "${flags[@]}" &&
        step "$p-build" cmake --build --preset "$p" --parallel &&
        step "$p-ctest" ctest --preset "$p"
    if [ -f "$work/$p-ctest.log" ]; then
        note "  $p: $(grep -E 'tests passed|tests failed' "$work/$p-ctest.log"); $(grep -cE 'canary' "$work/$p-ctest.log") canary lines"
    fi
done
cd "$top" || exit 1

# 2. Planted faults, each caught or not, and a clean program.
mkdir -p "$work/san"
cd "$work/san" || exit 1
cat > address.cpp << 'E'
int main() { int *p = new int[4]; delete[] p; volatile int x = p[1]; return x; }
E
cat > undefined.cpp << 'E'
#include <climits>
int main(int c, char **) { volatile int x = INT_MAX; x = x + c; return 0; }
E
cat > thread.cpp << 'E'
#include <thread>
int g;
int main() { std::thread a([] { g++; }), b([] { g++; }); a.join(); b.join(); }
E
cat > leak.cpp << 'E'
#include <cstdlib>
__attribute__((noinline)) void f() { volatile char *p = (char *)malloc(99); (void)p; }
int main() { f(); char z[4096]; for (volatile char &c : z) c = 0; return 0; }
E
cat > type.cpp << 'E'
int main() { float f = 1; volatile int i = *(int *)&f; return i == 0; }
E
cat > realtime.cpp << 'E'
#include <cstdlib>
void f() [[clang::nonblocking]] { free(malloc(9)); }
int main() { f(); }
E
cat > fuzzer.cpp << 'E'
#include <cstddef>
#include <cstdint>
extern "C" int LLVMFuzzerTestOneInput(const uint8_t *d, size_t n) { if (n > 2 && d[0] == 'a' && d[1] == 'b' && d[2] == 'c') __builtin_trap(); return 0; }
E
cat > ok.cpp << 'E'
#include <thread>
#include <vector>
int main() { std::vector<int> v(9); std::thread t([&] { v[0] = 1; }); t.join(); return 0; }
E
lib=${cxx_lib:-$root/lib}
for s in address undefined thread leak type realtime fuzzer; do
    # shellcheck disable=SC2086
    "$root/bin/clang++" -stdlib=libc++ $extra -std=c++23 -g -O0 -fsanitize="$s" -fno-sanitize-recover=undefined "$s.cpp" -L"$lib" -Wl,-rpath,"$lib" -lc++abi -o "bad-$s" > "bad-$s.build" 2>&1
    b=$?
    timeout 60 "./bad-$s" -max_total_time=40 > "bad-$s.out" 2>&1
    r=$?
    k=- kr=-
    if [ "$s" != fuzzer ]; then
        # shellcheck disable=SC2086
        "$root/bin/clang++" -stdlib=libc++ $extra -std=c++23 -g -O0 -fsanitize="$s" ok.cpp -L"$lib" -Wl,-rpath,"$lib" -lc++abi -o "ok-$s" >> "bad-$s.build" 2>&1
        k=$?
        timeout 60 "./ok-$s" > "ok-$s.out" 2>&1
        kr=$?
    fi
    note "$s: fault build=$b exit=$r; clean build=$k exit=$kr; $(grep -m 1 -oE 'SUMMARY: .{0,50}|runtime error: .{0,40}|TypeSanitizer: .{0,40}|deadly signal' "bad-$s.out") $(grep -m 1 -E 'error' "bad-$s.build")"
done
# libFuzzer's archive is built on libstdc++, so it links without -stdlib.
"$root/bin/clang++" ${extra%% -stdlib*} -std=c++23 -g -O0 -fsanitize=fuzzer fuzzer.cpp -o fuzz-std > fuzz-std.build 2>&1
b=$?
timeout 60 ./fuzz-std -max_total_time=40 > fuzz-std.out 2>&1
note "fuzzer on libstdc++: build=$b exit=$? $(grep -m 1 -oE 'deadly signal' fuzz-std.out) $(grep -m 1 error fuzz-std.build)"
cd "$top" || exit 1

# 3. The small tools, reached by a link from a folder of their own.
if [ -d "$env_dir" ]; then
    mkdir -p "$work/only"
    for t in actionlint zizmor ccache commitlint include-what-you-use iwyu_tool.py; do
        ln -sf "$env_dir/bin/$t" "$work/only/$t"
        note "$t by a link: $(PATH="$work/only:/usr/bin:/bin" timeout 60 "$work/only/$t" --version 2>&1 | head -n 1) | $(head -c 60 "$env_dir/bin/$t" | tr -d '\0' | head -n 1 | grep -a '^#!')"
    done
    note "commitlint with no node on the PATH at all: $(env -i PATH="$work/only" "$work/only/commitlint" --version 2>&1 | head -n 1)"
    note "commitlint told its prefix, node on no PATH: $(echo 'feat: a probe' | env -i HOME="$HOME" CONDA_PREFIX="$env_dir" PATH=/usr/bin:/bin "$env_dir/bin/commitlint" 2>&1 | head -n 1) (exit ${PIPESTATUS[0]})"
    note "commitlint by its own node: $("$env_dir/bin/node" "$env_dir/lib/node_modules/@commitlint/cli/cli.js" --version 2>&1 | head -n 1)"
    note "environment: $(du -sh "$env_dir" | cut -f 1)"
fi
if [ -d "$work/llvm" ]; then note "archive unpacked: $(du -sh "$work/llvm" | cut -f 1)"; fi
echo
echo "==== $variant on $arch"
cat "$sum"
{ echo "### $variant on $arch"; echo '```'; cat "$sum"; echo '```'; } >> "$GITHUB_STEP_SUMMARY"
exit "$failed"
