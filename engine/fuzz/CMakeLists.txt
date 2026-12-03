# The version parser's fuzzing (spec §3.8): libFuzzer's target, built in the
# `fuzzing` preset alone (the locked LLVM; Apple's clang has no fuzzer
# runtime), and the replay of its kept corpus, built and run in every preset
# as CTest's replay_parse_version, under the label core: a change to the
# parser or a new corpus file reruns it (validation/_ctest.py).

# The target's source compiles in every preset, so clang-tidy sees it and it
# cannot rot; only the fuzzing preset links libFuzzer's main.
if(SQ_FLAVOR STREQUAL "fuzzing")
  add_executable(fuzz_parse_version fuzz_parse_version.cpp)
  target_link_libraries(fuzz_parse_version PRIVATE sq_core)
  target_link_options(fuzz_parse_version PRIVATE -fsanitize=fuzzer)
else()
  add_library(sq_fuzz_parse_version OBJECT fuzz_parse_version.cpp)
endif()
foreach(target fuzz_parse_version sq_fuzz_parse_version)
  if(TARGET ${target})
    sq_target_options(${target})
    target_include_directories(${target} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
  endif()
endforeach()

add_executable(replay_parse_version replay_parse_version.cpp)
sq_stable_link(replay_parse_version)
sq_target_options(replay_parse_version)
target_include_directories(replay_parse_version PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(replay_parse_version PRIVATE sq_core)

# Each corpus file is an argument and a required file, so the checks hash its
# bytes into the group's identity, and a file added or edited reruns the
# test; the glob is redone at each build (CONFIGURE_DEPENDS).
file(GLOB corpus CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/corpus/parse_version/*")
add_test(NAME replay_parse_version COMMAND replay_parse_version ${corpus})
set_tests_properties(replay_parse_version PROPERTIES LABELS core)
sq_test_timeout(replay_parse_version)
sq_test_environment(replay_parse_version)
sq_test_data(replay_parse_version ${corpus})

# The moments' fuzzing (Phase 2), the same way and where the gram group is:
# the build with BLAS alone (SQ_BLAS, engine/CMakeLists.txt). Its corpus is
# replayed as CTest's replay_moments, under the label gram.
if(SQ_BLAS)
  if(SQ_FLAVOR STREQUAL "fuzzing")
    add_executable(fuzz_moments fuzz_moments.cpp)
    target_link_libraries(fuzz_moments PRIVATE sq_gram sq_core)
    target_link_options(fuzz_moments PRIVATE -fsanitize=fuzzer)
  else()
    add_library(sq_fuzz_moments OBJECT fuzz_moments.cpp)
  endif()
  foreach(target fuzz_moments sq_fuzz_moments)
    if(TARGET ${target})
      sq_target_options(${target})
      target_include_directories(${target} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
    endif()
  endforeach()

  add_executable(replay_moments replay_moments.cpp)
  sq_stable_link(replay_moments)
  sq_target_options(replay_moments)
  target_include_directories(replay_moments PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
  target_link_libraries(replay_moments PRIVATE sq_gram sq_core)

  file(GLOB moments_corpus CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/corpus/moments/*")
  add_test(NAME replay_moments COMMAND replay_moments ${moments_corpus})
  set_tests_properties(replay_moments PROPERTIES LABELS gram)
  sq_test_timeout(replay_moments)
  sq_test_environment(replay_moments)
  sq_test_data(replay_moments ${moments_corpus})
endif()

# The linear algebra's fuzzing (Phase 3a), the same way and where the linalg
# group is: the build with LAPACK alone (SQ_LAPACK, engine/CMakeLists.txt).
# Its corpus is replayed as CTest's replay_linalg, under the label linalg.
if(SQ_LAPACK)
  if(SQ_FLAVOR STREQUAL "fuzzing")
    add_executable(fuzz_linalg fuzz_linalg.cpp)
    target_link_libraries(fuzz_linalg PRIVATE sq_linalg sq_raw sq_core)
    target_link_options(fuzz_linalg PRIVATE -fsanitize=fuzzer)
  else()
    add_library(sq_fuzz_linalg OBJECT fuzz_linalg.cpp)
  endif()
  foreach(target fuzz_linalg sq_fuzz_linalg)
    if(TARGET ${target})
      sq_target_options(${target})
      target_include_directories(${target} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
    endif()
  endforeach()

  add_executable(replay_linalg replay_linalg.cpp)
  sq_stable_link(replay_linalg)
  sq_target_options(replay_linalg)
  target_include_directories(replay_linalg PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
  target_link_libraries(replay_linalg PRIVATE sq_linalg sq_raw sq_core)

  file(GLOB linalg_corpus CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/corpus/linalg/*")
  add_test(NAME replay_linalg COMMAND replay_linalg ${linalg_corpus})
  set_tests_properties(replay_linalg PROPERTIES LABELS linalg)
  sq_test_timeout(replay_linalg)
  sq_test_environment(replay_linalg)
  sq_test_data(replay_linalg ${linalg_corpus})
endif()
