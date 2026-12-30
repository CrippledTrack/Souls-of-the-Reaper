# Base and Update can run in different processes. Never let two Ninja instances
# write the same host archive or dependency database concurrently.
file(MAKE_DIRECTORY "${build}")
file(LOCK "${build}/build.lock" GUARD PROCESS)
if(toolchain)
    set(toolchain_arg "-DCMAKE_TOOLCHAIN_FILE=${toolchain}")
endif()
execute_process(COMMAND "${CMAKE_COMMAND}" -S "${CMAKE_CURRENT_LIST_DIR}" -B "${build}"
    -G Ninja ${toolchain_arg} "-DCMAKE_MAKE_PROGRAM=${ninja}" "-DCMAKE_CXX_COMPILER=${compiler}"
    "-DCMAKE_CXX_FLAGS=${flags}" "-DCMAKE_BUILD_TYPE=${config}" "-Drexglue_DIR=${sdk}"
    COMMAND_ERROR_IS_FATAL ANY OUTPUT_QUIET)
execute_process(COMMAND "${CMAKE_COMMAND}" --build "${build}" --target "${target}" --parallel 1
    COMMAND_ERROR_IS_FATAL ANY)
