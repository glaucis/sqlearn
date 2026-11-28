#!/usr/bin/env bash
# A temporary probe (removed once its question is answered): why a C++
# exception aborts the Python process on GitHub's macos-26 runner.
set -uo pipefail
work=$(mktemp -d)
echo "== versions"; sw_vers; clang++ --version | head -1; ld -v 2>&1 | head -1
cat > "$work/t.cpp" <<'CPP'
#include <cstdio>
#include <stdexcept>
__attribute__((noinline)) void thrower(int x) { if (x) throw std::runtime_error("x"); }
__attribute__((noinline)) int middle(int x) { thrower(x); return x + 1; }
extern "C" int probe(int x) { try { return middle(x); } catch (const std::exception &) { return 42; } }
int main(int argc, char **) { std::printf("exe caught: %d\n", probe(argc)); }
CPP
for flags in "" "-mbranch-protection=standard" "-mbranch-protection=standard -Wl,-no_compact_unwind"; do
  clang++ -std=c++23 -O2 $flags "$work/t.cpp" -o "$work/t" && "$work/t"; echo "exe [$flags] exit=$?"
  clang++ -std=c++23 -O2 -shared -fPIC $flags "$work/t.cpp" -o "$work/t.dylib" &&
    python3 -c "import ctypes,sys; print('dylib caught:', ctypes.CDLL(sys.argv[1]).probe(1))" "$work/t.dylib"
  echo "dylib [$flags] exit=$?"
done
echo "== the wheel"
uv venv -q --python 3.12 "$work/venv" && uv pip install -q --python "$work/venv/bin/python" dist/*.whl
cat > "$work/repro.py" <<'PY'
import duckdb
from sqlearn._native import count_rows
try:
    count_rows(duckdb.connect(), "t")
except duckdb.CatalogException as e:
    print("module caught:", type(e).__name__)
PY
(cd "$work" && "$work/venv/bin/python" -X faulthandler repro.py); echo "module exit=$?"
(cd "$work" && "$work/venv/bin/python" -c "import duckdb; duckdb.connect().sql('select * from t')" 2>&1 | tail -2); echo "duckdb alone exit=$?"
