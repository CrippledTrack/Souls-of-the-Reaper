#include <rex/app/title_app.h>
#include <rex/filesystem/file_system.h>

// Both SDK-generated init files export this entry point. Including diablo3_init.h
// here would also pull in the title-specific PPC configuration and every guest declaration.
rex::kernel::RecompiledModule& GetRecompiledModule();

#ifdef SOULS_ENABLE_EXTRA_FEATURES
#include "pc_startup.h"
#include "pc_features.h"
#include <rex/settings_registry.h>
#endif

class Diablo3App final : public rex::app::TitleApp {
 public:
  Diablo3App() : TitleApp("diablo3", GetRecompiledModule()) {}

 protected:
#ifdef SOULS_ENABLE_EXTRA_FEATURES
  rex::Result<void> OnConfigure(rex::SettingsRegistry& settings) override {
    REX_TRY_VOID(TitleApp::OnConfigure(settings));
    return settings.Register(d3::features::Options());
  }

  rex::Result<void> OnInit() override {
    REX_TRY_VOID(TitleApp::OnInit());
    d3::features::InitializePC();
    return rex::Ok();
  }

  void OnRun() override {
    while (!rex::app::IsShutdownRequested() && RunFrame())
      d3::features::UpdatePC();
  }

  void OnTitleUnload(rex::kernel::TitleRuntime& title) override {
    d3::features::ResetGlyphs();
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
    return TitleApp::OnTitleLaunch(title);
  }
};

REX_TITLE_APP(Diablo3App)
