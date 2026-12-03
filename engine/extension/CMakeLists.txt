# The sqlearn DuckDB extension: its SQL functions and its load-time settings.
# DuckDB's build adds this directory (sqlearn_config.cmake); the archive is
# linked into _duckdb only, so no loadable .duckdb_extension is made.
cmake_minimum_required(VERSION 3.29)

project(SqlearnExtension LANGUAGES CXX)

# This directory is ours inside DuckDB's: the flavour's levels alone
# (hardening.cmake).
sq_flavor_levels_only()

build_static_extension(sqlearn src/sqlearn_extension.cpp)
# sqlearn_gram, where the gram group is built (SQ_BLAS, engine/CMakeLists.txt):
# Accelerate on macOS, OpenBLAS on Linux, none on Windows until #89, where
# the extension is as it was, without the function. SQ_GRAM tells its entry
# to register it. Its objects (gram/moments.cpp, raw/blas.cpp) are
# in _duckdb with the rest of ours, or in this archive for the SQL tests
# (engine/sqllogic/CMakeLists.txt).
if(SQ_BLAS)
  target_sources(sqlearn_extension PRIVATE src/gram_function.cpp)
  target_compile_definitions(sqlearn_extension PRIVATE SQ_GRAM)
endif()
# sqlearn_eigh, sqlearn_cholesky, sqlearn_solve and sqlearn_inv, where the
# linalg group is built (SQ_LAPACK, engine/CMakeLists.txt): macOS and Linux,
# not Windows until its port resumes (#89). SQ_LINALG tells the entry to register them;
# the linalg group's objects (and raw/lapack.cpp) are found as gram's are.
if(SQ_LAPACK)
  target_sources(sqlearn_extension PRIVATE src/linalg_functions.cpp)
  target_compile_definitions(sqlearn_extension PRIVATE SQ_LINALG)
endif()
set_target_properties(
  sqlearn_extension
  PROPERTIES
    CXX_STANDARD ${SQ_CXX_STANDARD}
    CXX_STANDARD_REQUIRED ON
    CXX_EXTENSIONS OFF
    CXX_VISIBILITY_PRESET hidden
    VISIBILITY_INLINES_HIDDEN ON
)
# DuckDB's directories give this target their headers as ordinary include
# directories; as system ones instead, our warnings (as errors) cover our
# code and not theirs.
get_target_property(sq_duckdb_includes sqlearn_extension INCLUDE_DIRECTORIES)
set_property(TARGET sqlearn_extension PROPERTY INCLUDE_DIRECTORIES "")
target_include_directories(sqlearn_extension SYSTEM PRIVATE ${sq_duckdb_includes})
# core/version.hpp, gram/moments.hpp, linalg/ and raw/: their objects are compiled
# into _duckdb with the rest of sqlearn's, and this archive resolves them
# there at the link.
target_include_directories(sqlearn_extension PRIVATE "${SQ_ENGINE_DIR}/src")
# sqlearn's warnings, floating-point rule and flavour, as on every group
# (engine/cmake/warnings.cmake, hardening.cmake).
sq_target_warnings(sqlearn_extension)
sq_target_flavor(sqlearn_extension)
