# Shadow shares the compiled guest with the standard hosts. Only the three
# translation units that intercept guest calls need title-specific builds.
set(shadow_dir "${CMAKE_CURRENT_LIST_DIR}/../src/experiments")
set(sdk "${CMAKE_CURRENT_LIST_DIR}/../../third_party/rexglue-sdk")
find_path(shadow_vk_headers vulkan/vulkan.h HINTS "${sdk}/thirdparty/Vulkan-Headers/include" "$ENV{VULKAN_SDK}/Include" "$ENV{VULKAN_SDK}/include" REQUIRED)
if(WIN32 AND CMAKE_CROSSCOMPILING AND CMAKE_SYSTEM_PROCESSOR MATCHES "^(ARM64|arm64|aarch64)$")
    # The host Wine package only supplies an x64 import library. Generate ARM64
    # import stubs from the Vulkan declarations. LLD pulls in only symbols used.
    find_program(shadow_dlltool llvm-dlltool REQUIRED)
    set(shadow_vulkan "${CMAKE_CURRENT_BINARY_DIR}/vulkan-1.lib")
    set(vk_def "${CMAKE_CURRENT_BINARY_DIR}/vulkan-1.def")
    set(exports "LIBRARY vulkan-1.dll\nEXPORTS\n")
    foreach(header vulkan_core.h vulkan_win32.h)
        set(path "${shadow_vk_headers}/vulkan/${header}")
        set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${path}")
        file(STRINGS "${path}" prototypes REGEX "^VKAPI_ATTR .* VKAPI_CALL vk")
        foreach(proto IN LISTS prototypes)
            string(REGEX REPLACE "^.* VKAPI_CALL (vk[A-Za-z0-9_]+).*" "\\1" symbol "${proto}")
            string(APPEND exports "${symbol}\n")
        endforeach()
    endforeach()
    file(CONFIGURE OUTPUT "${vk_def}" CONTENT "${exports}" @ONLY)
    add_custom_command(OUTPUT "${shadow_vulkan}"
        COMMAND "${shadow_dlltool}" -m arm64 -d "${vk_def}" -l "${shadow_vulkan}"
        DEPENDS "${vk_def}" VERBATIM)
    add_custom_target(shadow_imports DEPENDS "${shadow_vulkan}")
elseif(WIN32 AND CMAKE_CROSSCOMPILING)
    # Link the Windows loader import library, never the Linux Vulkan loader.
    find_file(shadow_vulkan NAMES vulkan-1.lib libvulkan-1.a
        HINTS "$ENV{VULKAN_SDK}/Lib" "$ENV{VULKAN_SDK}/lib"
        PATHS /usr/lib/wine/x86_64-windows /usr/lib64/wine/x86_64-windows
              /usr/lib/x86_64-linux-gnu/wine/x86_64-windows
        NO_DEFAULT_PATH REQUIRED)
else()
    find_library(shadow_vulkan NAMES vulkan vulkan-1 HINTS "$ENV{VULKAN_SDK}/Lib" "$ENV{VULKAN_SDK}/lib" REQUIRED)
endif()
find_library(shadow_sdl NAMES SDL3 PATHS "${rexglue_DIR}/../.." NO_DEFAULT_PATH REQUIRED)

function(souls_shadow_host target title)
    set(root "${CMAKE_CURRENT_FUNCTION_LIST_DIR}")
    add_executable(${target} EXCLUDE_FROM_ALL "${root}/main.cpp" "${root}/pc_startup.cpp"
        "${root}/../src/features/pc_features_storage.cpp"
        "${shadow_dir}/shadow_renderer.cpp" "${shadow_dir}/shadow_snapshot.cpp"
        "${shadow_dir}/shadow_textures.cpp" "${shadow_dir}/shadow_shaders.cpp"
        "${shadow_dir}/shadow_compare.cpp" "${shadow_dir}/stock/platform.cpp"
        "${shadow_dir}/stock/overlay.cpp")
    target_compile_definitions(${target} PRIVATE SOULS_SHADOW=1 VK_ENABLE_BETA_EXTENSIONS)
    target_include_directories(${target} PRIVATE "${shadow_dir}/.." "${shadow_vk_headers}")
    if(TARGET shadow_imports)
        add_dependencies(${target} shadow_imports)
    endif()
    target_link_libraries(${target} PRIVATE "${shadow_vulkan}" "${shadow_sdl}")
    set_target_properties(${target} PROPERTIES OUTPUT_NAME diablo3
        RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/shadow")

    set(titles "${title}")
    if(title STREQUAL "native")
        set(titles base update)
    endif()
    foreach(image IN LISTS titles)
        set(hooks "${target}_hooks_${image}")
        add_library(${hooks} OBJECT "${shadow_dir}/draw_trace.cpp"
            "${shadow_dir}/shader_capture.cpp" "${shadow_dir}/shadow_aspect.cpp")
        target_include_directories(${hooks} PRIVATE "${root}" "${shadow_dir}/..")
        target_link_libraries(${hooks} PRIVATE rex::sdk)
        rexglue_apply_target_settings(${hooks})
        target_compile_definitions(${hooks} PRIVATE SOULS_SHADOW=1)
        if(image STREQUAL "update")
            target_compile_definitions(${hooks} PRIVATE SOULS_TITLE_UPDATE=1)
        endif()
        if(title STREQUAL "native")
            target_compile_definitions(${hooks} PRIVATE SOULS_NATIVE_VARIANTS=1)
        endif()
        if(TARGET ${title}_codegen)
            add_dependencies(${hooks} ${title}_codegen)
        endif()
        target_link_libraries(${target} PRIVATE ${hooks})
        set_property(TARGET ${target} APPEND PROPERTY SHADOW_HOOKS "$<TARGET_OBJECTS:${hooks}>")
    endforeach()
endfunction()

# Only the Shadow link needs to intercept calls between shared functions.
# Normal, Basic and Shadow all use the same splitter output and object files.
function(shadow_aliases target title original result)
    set(generator "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../../scripts/shadow_hooks.py")
    set(out "${CMAKE_CURRENT_BINARY_DIR}/${target}_routes")
    get_filename_component(extension "${original}" LAST_EXT)
    set(nm "${CMAKE_NM}")
    if(WIN32)
        find_program(shadow_nm llvm-nm REQUIRED)
        set(nm "${shadow_nm}")
    endif()
    get_target_property(objects ${target} SHADOW_HOOKS)
    add_custom_command(OUTPUT "${out}${extension}" "${out}.cpp"
        COMMAND Python3::Interpreter "${generator}" "${original}" "${out}" "${title}" "${nm}" ${objects}
        DEPENDS "${generator}" "${original}" ${objects}
        COMMAND_EXPAND_LISTS VERBATIM)
    target_sources(${target} PRIVATE "${out}.cpp")
    target_include_directories(${target} PRIVATE "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/shared")
    set(${result} "${out}${extension}" PARENT_SCOPE)
endfunction()
