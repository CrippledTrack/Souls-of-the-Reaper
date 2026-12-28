#include <rex/hid/input_system.h>
#include <rex/logging/log_category.h>
#include <rex/ui/ui_system.h>
#include <SDL3/SDL.h>
#include <atomic>

#if defined(_WIN32)
#define VK_USE_PLATFORM_WIN32_KHR
#elif defined(__APPLE__)
#include <SDL3/SDL_metal.h>
#define VK_USE_PLATFORM_METAL_EXT
#else
#define VK_USE_PLATFORM_XLIB_KHR
#define VK_USE_PLATFORM_WAYLAND_KHR
#endif
#include "platform.h"

namespace d3::shadow::stock {
namespace {
rex::NativeWindow target;
SDL_Window *secondary = nullptr;
#ifdef __APPLE__
SDL_MetalView secondary_view = nullptr;
#endif
std::atomic<uint64_t> size_px{0};
bool f9 = false;

void RefreshSize() {
  int w = 0, h = 0;
  SDL_GetWindowSizeInPixels(static_cast<SDL_Window *>(target.sdl), &w, &h);
  size_px = (uint64_t(w) << 32) | uint32_t(h);
}
}  // namespace

// All SDL calls stay on the app thread. The renderer owns only the Vulkan surface.
bool OpenWindow(bool game) {
  auto native = REX_UI()->GetNativeWindow();
  if (!native || !native->sdl) {
    REXLOG_ERROR("shadow_renderer: expected an SDL window");
    return false;
  }
  target = *native;
  if (!game) {
    SDL_WindowFlags flags = SDL_WINDOW_RESIZABLE | SDL_WINDOW_NOT_FOCUSABLE;
#ifdef __linux__
    flags |= SDL_WINDOW_VULKAN;
#elif defined(__APPLE__)
    flags |= SDL_WINDOW_HIGH_PIXEL_DENSITY;
#endif
    secondary = SDL_CreateWindow("Diablo III - experimental Vulkan renderer", 1280, 720, flags);
    if (!secondary) {
      REXLOG_ERROR("shadow_renderer: SDL_CreateWindow failed: {}", SDL_GetError());
      return false;
    }
    target.sdl = secondary;
    const auto props = SDL_GetWindowProperties(secondary);
#if defined(_WIN32)
    target.window = SDL_GetPointerProperty(props, SDL_PROP_WINDOW_WIN32_HWND_POINTER, nullptr);
#elif defined(__APPLE__)
    target.window = SDL_GetPointerProperty(props, SDL_PROP_WINDOW_COCOA_WINDOW_POINTER, nullptr);
    secondary_view = SDL_Metal_CreateView(secondary);
    target.layer = secondary_view ? SDL_Metal_GetLayer(secondary_view) : nullptr;
#else
    target.window = target.type == rex::NativeWindow::Type::kWayland
        ? SDL_GetPointerProperty(props, SDL_PROP_WINDOW_WAYLAND_SURFACE_POINTER, nullptr)
        : reinterpret_cast<void *>(SDL_GetNumberProperty(props, SDL_PROP_WINDOW_X11_WINDOW_NUMBER, 0));
#endif
  }
#if defined(_WIN32)
  const bool ready = target.type == rex::NativeWindow::Type::kWin32 && target.window;
#elif defined(__APPLE__)
  const bool ready = target.type == rex::NativeWindow::Type::kCocoa && target.layer;
#else
  const bool ready = target.window && target.display &&
      (target.type == rex::NativeWindow::Type::kWayland || target.type == rex::NativeWindow::Type::kX11);
#endif
  if (!ready) {
    CloseWindow();
    REXLOG_ERROR("shadow_renderer: missing native surface handles");
    return false;
  }
  RefreshSize();
  return true;
}

bool PollWindow() {
  RefreshSize();
  const bool down = REX_INPUT()->IsKeyDown(rex::VirtualKey::kF9);
  const bool pressed = down && !f9;
  f9 = down;
  return pressed;
}

void CloseWindow() {
#ifdef __APPLE__
  if (secondary_view)
    SDL_Metal_DestroyView(secondary_view);
  secondary_view = nullptr;
#endif
  if (secondary)
    SDL_DestroyWindow(secondary);
  secondary = nullptr;
  target = {};
  f9 = false;
}

void ClientSize(int *width, int *height) {
  const auto size = size_px.load();
  *width = int(size >> 32);
  *height = int(uint32_t(size));
}

std::unique_ptr<VulkanInstance> VulkanInstance::Create(bool, bool) {
  auto instance = std::make_unique<VulkanInstance>();
  const char *extensions[] = {VK_KHR_SURFACE_EXTENSION_NAME,
#if defined(_WIN32)
    VK_KHR_WIN32_SURFACE_EXTENSION_NAME
#elif defined(__APPLE__)
    VK_EXT_METAL_SURFACE_EXTENSION_NAME, VK_KHR_PORTABILITY_ENUMERATION_EXTENSION_NAME
#else
    target.type == rex::NativeWindow::Type::kWayland ? VK_KHR_WAYLAND_SURFACE_EXTENSION_NAME
                                                     : VK_KHR_XLIB_SURFACE_EXTENSION_NAME
#endif
  };
  VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
  app.pApplicationName = "Diablo III Shadow";
  app.apiVersion = VK_API_VERSION_1_3;
  VkInstanceCreateInfo info{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
  info.pApplicationInfo = &app;
#ifdef __APPLE__
  info.flags = VK_INSTANCE_CREATE_ENUMERATE_PORTABILITY_BIT_KHR;
#endif
  info.enabledExtensionCount = std::size(extensions);
  info.ppEnabledExtensionNames = extensions;
  if (vkCreateInstance(&info, nullptr, &instance->handle_) != VK_SUCCESS)
    return nullptr;
  return instance;
}

void VulkanInstance::EnumeratePhysicalDevices(std::vector<VkPhysicalDevice>& devices) const {
  uint32_t count = 0;
  if (vkEnumeratePhysicalDevices(handle_, &count, nullptr) != VK_SUCCESS || !count)
    return;
  devices.resize(count);
  if (vkEnumeratePhysicalDevices(handle_, &count, devices.data()) != VK_SUCCESS)
    devices.clear();
}

bool CreateSurface(VkInstance instance, VkSurfaceKHR *surface) {
  VkResult result;
#if defined(_WIN32)
  VkWin32SurfaceCreateInfoKHR info{VK_STRUCTURE_TYPE_WIN32_SURFACE_CREATE_INFO_KHR};
  info.hinstance = GetModuleHandleW(nullptr);
  info.hwnd = static_cast<HWND>(target.window);
  result = vkCreateWin32SurfaceKHR(instance, &info, nullptr, surface);
#elif defined(__APPLE__)
  VkMetalSurfaceCreateInfoEXT info{VK_STRUCTURE_TYPE_METAL_SURFACE_CREATE_INFO_EXT};
  info.pLayer = static_cast<const CAMetalLayer *>(target.layer);
  result = vkCreateMetalSurfaceEXT(instance, &info, nullptr, surface);
#else
  if (target.type == rex::NativeWindow::Type::kWayland) {
    VkWaylandSurfaceCreateInfoKHR info{VK_STRUCTURE_TYPE_WAYLAND_SURFACE_CREATE_INFO_KHR};
    info.display = static_cast<wl_display *>(target.display);
    info.surface = static_cast<wl_surface *>(target.window);
    result = vkCreateWaylandSurfaceKHR(instance, &info, nullptr, surface);
  } else {
    VkXlibSurfaceCreateInfoKHR info{VK_STRUCTURE_TYPE_XLIB_SURFACE_CREATE_INFO_KHR};
    info.dpy = static_cast<Display *>(target.display);
    info.window = reinterpret_cast<uintptr_t>(target.window);
    result = vkCreateXlibSurfaceKHR(instance, &info, nullptr, surface);
  }
#endif
  if (result != VK_SUCCESS)
    REXLOG_ERROR("shadow_renderer: surface creation failed ({})", int(result));
  return result == VK_SUCCESS;
}
}  // namespace d3::shadow::stock
