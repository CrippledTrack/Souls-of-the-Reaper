#include "pc_startup.h"
#ifdef SOULS_SHADOW_016
#include "experiments/shadow_renderer.h"
#include "experiments/shadow_shaders.h"
#endif
#include "pc_features.h"
#include "pc_features_logic.h"

#include <rex/apu/audio_system.h>
#include <rex/gpu/graphics_system.h>
#include <rex/hid/input_system.h>
#include <rex/logging/log_category.h>
#include <rex/path_settings.h>
#include <rex/ui/ui_system.h>
#include <atomic>
#include <chrono>
#include <format>

namespace d3::features {
namespace {
std::atomic<int> selected_mode{1};
std::atomic<int> requested_mode{0};
}

PCSettings& Options() {
  static PCSettings settings;
  return settings;
}

bool Enabled() { return Options().extra_features.Get(); }

void InitializePC() {
  auto& gpu = REX_GRAPHICS()->GetSettings();
  selected_mode = REX_UI()->GetSettings().fullscreen.Get() ? 2 : 1;
  REXLOG_INFO("PC features: {}, render scale {}x{}, window mode {}",
              Enabled() ? "enabled" : "disabled", gpu.resolution_scale_x.Get(),
              gpu.resolution_scale_y.Get(), WindowModeLabel(selected_mode.load()));
}

int SelectedWindowMode() { return selected_mode.load(); }

bool SelectWindowMode(int mode) {
  try {
    SaveWindowMode(REX_PATHS().user_root.Get() / kSettingsFile, mode);
    requested_mode = mode;
    return true;
  } catch (const std::exception& error) {
    REXLOG_ERROR("PC window mode: {}", error.what());
    return false;
  }
}

// Guest hooks enqueue changes. Only the UI thread updates the native window.
void UpdatePC() {
  auto& fullscreen = REX_UI()->GetSettings().fullscreen;
  static bool was_down = false;
  const bool down = REX_INPUT()->IsKeyDown(rex::VirtualKey::kF11);
  int mode = requested_mode.exchange(0);
  if (down && !was_down && !mode)
    mode = fullscreen.Get() ? 1 : 2;
  was_down = down;
  if (mode) {
    if (auto result = fullscreen.Set(rex::SettingLayer::kRuntime, mode == 2); !result)
      REXLOG_ERROR("PC window mode: {}", result.error().message);
  }
  selected_mode = fullscreen.Get() ? 2 : 1;
  // Use the SDK's guest frame counters instead of intercepting VdSwap.
  using namespace std::chrono;
  static auto next = steady_clock::now();
  const auto now = steady_clock::now();
  if (now < next)
    return;
  next = now + milliseconds(500);
  if (Options().audio_stats.Get()) {
    if (auto* audio = REX_AUDIO()) {
      const auto mix = audio->GetStats();
      REXLOG_INFO("Audio stats: streams={} queued={} max={} underruns={} latency_us={} channels={}",
                  mix.open_streams, mix.queued_frames, audio->GetSettings().max_queued_frames.Get(),
                  mix.underruns, mix.latency_us, audio->GetOutputChannels());
    }
  }
  auto& graphics = *REX_GRAPHICS();
  const auto stats = graphics.GetFrameStats();
  if (!stats.frame_count)
    return;
  if (Enabled())
    RequestGlyphUpdate();
  const auto video = REX_UI()->GetVideoMode();
  const auto window = REX_INPUT()->GetPointer();
  auto& gpu = graphics.GetSettings();
  uint32_t width = video.width * gpu.resolution_scale_x.Get();
  uint32_t height = video.height * gpu.resolution_scale_y.Get();
  auto driver = graphics.GetDriverName();
#ifdef SOULS_SHADOW_016
  if (shadow::HasTakenOver()) {
    driver = "Shadow Vulkan";
    shadow::RenderSize(&width, &height);
    uint32_t converted, remaining;
    shadow::shaders::Progress(&converted, &remaining);
    if (remaining)
      driver += std::format(" | Converting shaders {}/{}", converted, converted + remaining);
  }
#endif
  auto text = std::format("Souls of the Reaper | {:.1f} FPS | Render {}x{}", stats.fps, width, height);
  if (window.window_width && window.window_height)
    text += std::format(" | Window {}x{}", window.window_width, window.window_height);
  text += " | " + driver;
  if (auto result = REX_UI()->GetSettings().title.Set(rex::SettingLayer::kRuntime, text); !result)
    REXLOG_WARN("Window title: {}", result.error().message);
  static bool logged = false;
  if (!logged && stats.frame_count >= 60) {
    REXLOG_INFO("Frame telemetry: {} guest frames, {}", stats.frame_count, text);
    logged = true;
  }
}
}  // namespace d3::features
