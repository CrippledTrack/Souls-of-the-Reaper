#include <rex/app/title_app.h>
#ifdef SOULS_SHADOW_016
#include "experiments/stock/settings.h"
#endif
#include <rex/filesystem/file_system.h>
#if REX_PLATFORM_LINUX
#include <rex/apu/audio_driver.h>
#include <cstdlib>
#include <string>
#endif

#ifdef SOULS_NATIVE_VARIANTS
#include "diablo3_init.h"
#else
// Both SDK-generated init files export this entry point. Including diablo3_init.h
// here would also pull in the title-specific PPC configuration and every guest declaration.
rex::kernel::RecompiledModule& GetRecompiledModule();
#endif

#ifdef SOULS_ENABLE_EXTRA_FEATURES
#include "pc_startup.h"
#include "pc_features.h"
#include <rex/settings_registry.h>
#endif

class Diablo3App final : public rex::app::TitleApp {
 public:
#ifdef SOULS_NATIVE_VARIANTS
  Diablo3App() : TitleApp("diablo3", GetRecompiledModules())
#else
  Diablo3App() : TitleApp("diablo3", GetRecompiledModule())
#endif
  {
#if REX_PLATFORM_LINUX
    // Request one guest mix period per SDL pull before Init opens audio.
    // Larger pulls bunch the guest callbacks together and cause crackling.
    // Preserve any explicit SDL buffer size from the environment.
    const auto frames = std::to_string(rex::apu::kAudioChannelSamples);
    ::setenv("SDL_AUDIO_DEVICE_SAMPLE_FRAMES", frames.c_str(), 0);
#endif
  }

 protected:
#ifdef SOULS_ENABLE_EXTRA_FEATURES
  rex::Result<void> OnConfigure(rex::SettingsRegistry& settings) override {
    REX_TRY_VOID(TitleApp::OnConfigure(settings));
#ifdef SOULS_SHADOW_016
    REX_TRY_VOID(settings.Register(d3::shadow::Options()));
#endif
    return settings.Register(d3::features::Options());
  }

  rex::Result<void> OnInit() override {
    REX_TRY_VOID(TitleApp::OnInit());
    d3::features::InitializePC();
    return rex::Ok();
  }

  void OnRun() override {
    while (!rex::app::IsShutdownRequested() && RunFrame()) {
      d3::features::UpdatePC();
#ifdef SOULS_SHADOW_016
      d3::shadow::UpdateWindow();
#endif
    }
  }

  void OnTitleUnload(rex::kernel::TitleRuntime& title) override {
#ifdef SOULS_SHADOW_016
    d3::shadow::Shutdown();
#endif
    d3::features::ResetTitleFeatures();
    TitleApp::OnTitleUnload(title);
  }
#endif

  rex::Result<void> OnTitleLaunch(rex::kernel::TitleRuntime& title) override {
    // The guest alternates its cache: link between these two device names.
    // RexGlue's standard cache partitions live under a different path.
    auto& fs = title.GetFileSystem();
    for (const char* path : {R"(\Device\cache0)", R"(\Device\cache1)"}) {
      rex::filesystem::MountEntry cache;
      cache.path = path;
      cache.type = rex::filesystem::ProviderType::kMemory;
      cache.flags = rex::filesystem::MountFlags::kWritable;
      REX_TRY_VOID(fs.Mount(cache));
    }
    // The disc checks for patches even when no title update is installed.
    if (!fs.FindLink("update:")) {
      rex::filesystem::MountEntry empty_update;
      empty_update.path = "update:";
      empty_update.type = rex::filesystem::ProviderType::kMemory;
      REX_TRY_VOID(fs.Mount(empty_update));
    }
#ifdef SOULS_SHADOW_016
    d3::shadow::Initialize();
#endif
    return TitleApp::OnTitleLaunch(title);
  }
};

REX_TITLE_APP(Diablo3App)
