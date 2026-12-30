cmake_minimum_required(VERSION 3.25)
project(diablo3 LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(rexglue 0.16.0 EXACT REQUIRED CONFIG)
if(CMAKE_CROSSCOMPILING AND SOULS_HOST_REXGLUE)
    # Generate guest sources on the build machine, link the target SDK.
    set_property(TARGET rex::rexglue PROPERTY IMPORTED_LOCATION_RELEASE "${SOULS_HOST_REXGLUE}")
endif()
# Stock SDK variant dispatch, isolated from the two single-title trees.
if(SOULS_NATIVE_VARIANTS)
    rexglue_project(native OUTPUT_DIR generated/native)
    set(hosts diablo3)
    add_executable(diablo3 main.cpp)
    if(SOULS_ENABLE_EXTRA_FEATURES OR SOULS_SHADOW)
        include(pc.cmake)
    endif()
    if(SOULS_ENABLE_EXTRA_FEATURES)
        add_executable(diablo3_pc main.cpp pc_startup.cpp ../src/features/pc_features_storage.cpp)
        souls_configure_native_pc(diablo3_pc)
        set_target_properties(diablo3_pc PROPERTIES OUTPUT_NAME diablo3
            RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/normal")
        list(APPEND hosts diablo3_pc)
    endif()
    if(SOULS_SHADOW)
        include(shadow.cmake)
        souls_shadow_host(diablo3_shadow native)
        souls_configure_native_pc(diablo3_shadow)
        file(GENERATE OUTPUT "$<TARGET_FILE_DIR:diablo3_shadow>/rexglue-0.16.0" CONTENT "native-shadow\n")
        list(APPEND hosts diablo3_shadow)
    endif()
    if(SOULS_SHARE_NATIVE AND GENERATED_SOURCES)
        include(shared/native.cmake)
        # The split targets replace the SDK's default object library.
        set(REXGLUE_ENTRYPOINT_GENERATED_SOURCES "")
    endif()
    foreach(host IN LISTS hosts)
        target_compile_definitions(${host} PRIVATE SOULS_NATIVE_VARIANTS=1)
        if(SOULS_SHARE_NATIVE AND GENERATED_SOURCES)
            link_native_guest(${host})
        endif()
        rexglue_setup_target(${host})
    endforeach()
    return()
endif()

# Keep each local manifest and its generated sources together. The SDK tracks
# the manifest, executable and included function hints through its depfile.
if(SOULS_TITLE_UPDATE)
    set(variant update)
else()
    set(variant base)
endif()
rexglue_project(${variant} OUTPUT_DIR generated/${variant})

# The ARM64 Windows backend takes minutes to lower a single function with
# 136k calls. Reuse the shared registrar after checking every mapping.
if(WIN32 AND CMAKE_SYSTEM_PROCESSOR MATCHES "^(ARM64|arm64|aarch64)$" AND GENERATED_SOURCES)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    set(checker "${CMAKE_CURRENT_SOURCE_DIR}/../../scripts/shared_guest.py")
    set(generated "${REXGLUE_ENTRYPOINT_INCLUDE_DIR}")
    set(registrar "${CMAKE_CURRENT_BINARY_DIR}/checked_register.cpp")
    add_custom_command(OUTPUT "${registrar}"
        COMMAND Python3::Interpreter "${checker}" "${generated}" --check-registration
        COMMAND "${CMAKE_COMMAND}" -E copy "${CMAKE_CURRENT_SOURCE_DIR}/shared/register.cpp" "${registrar}"
        DEPENDS "${checker}" "${generated}/diablo3_init.cpp" "${generated}/diablo3_register.cpp"
                "${CMAKE_CURRENT_SOURCE_DIR}/shared/register.cpp" ${variant}_codegen
        VERBATIM)
    list(REMOVE_ITEM REXGLUE_ENTRYPOINT_GENERATED_SOURCES "${generated}/diablo3_register.cpp")
    list(APPEND REXGLUE_ENTRYPOINT_GENERATED_SOURCES "${registrar}")
endif()

# Keep each existing Ninja tree (and its expensive guest objects) intact.
# A separate Ninja tree owns the two title-independent host archives.
function(souls_link_host exe target)
    string(SHA256 key "${CMAKE_CXX_COMPILER}|${CMAKE_CXX_COMPILER_TARGET}|${CMAKE_TOOLCHAIN_FILE}|${CMAKE_CXX_FLAGS}|${CMAKE_BUILD_TYPE}|${rexglue_DIR}")
    string(SUBSTRING "${key}" 0 16 key)
    get_filename_component(build "${CMAKE_CURRENT_BINARY_DIR}/../linux-host-016/${key}" ABSOLUTE)
    set(archive "${build}/${CMAKE_STATIC_LIBRARY_PREFIX}${target}${CMAKE_STATIC_LIBRARY_SUFFIX}")
    add_custom_target(${target}
        COMMAND "${CMAKE_COMMAND}" "-Dbuild=${build}" "-Dtarget=${target}"
            "-Dtoolchain=${CMAKE_TOOLCHAIN_FILE}" "-Dninja=${CMAKE_MAKE_PROGRAM}" "-Dcompiler=${CMAKE_CXX_COMPILER}"
            "-Dflags=${CMAKE_CXX_FLAGS}" "-Dconfig=${CMAKE_BUILD_TYPE}" "-Dsdk=${rexglue_DIR}"
            -P "${CMAKE_CURRENT_SOURCE_DIR}/host/build.cmake"
        BYPRODUCTS "${archive}"
        COMMENT "Checking shared ${target} archive"
        VERBATIM)
    add_dependencies(${exe} ${target})
    target_link_libraries(${exe} PRIVATE "${archive}")
endfunction()

add_executable(diablo3)
souls_link_host(diablo3 host_basic)
rexglue_setup_target(diablo3)

if(SOULS_ENABLE_EXTRA_FEATURES OR SOULS_SHADOW)
    include(pc.cmake)
endif()

# Reuse the SDK's generated object library. Keep the PC host and its runtime
# files separate so the basic executable remains available for comparisons.
if(SOULS_ENABLE_EXTRA_FEATURES)
    add_executable(diablo3_pc)
    souls_configure_pc(diablo3_pc "${variant}" "${SOULS_BASE_XEX}")
    souls_link_host(diablo3_pc host_pc)
    set_target_properties(diablo3_pc PROPERTIES OUTPUT_NAME diablo3
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/normal")
    rexglue_setup_target(diablo3_pc)
endif()


# Package this file beside the executable so the launcher can identify the host
# without guessing its SDK or title variant from the user's installed game data.
file(GENERATE OUTPUT "$<TARGET_FILE_DIR:diablo3>/rexglue-0.16.0" CONTENT "${variant}-basic\n")
if(TARGET diablo3_pc)
    file(GENERATE OUTPUT "$<TARGET_FILE_DIR:diablo3_pc>/rexglue-0.16.0" CONTENT "${variant}\n")
endif()

if(SOULS_SHADOW)
    include(shadow.cmake)
    souls_shadow_host(diablo3_shadow "${variant}")
    souls_configure_pc(diablo3_shadow "${variant}" "${SOULS_BASE_XEX}")
    rexglue_setup_target(diablo3_shadow)
    file(GENERATE OUTPUT "$<TARGET_FILE_DIR:diablo3_shadow>/rexglue-0.16.0" CONTENT "${variant}-shadow\n")
endif()
