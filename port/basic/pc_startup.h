#pragma once

#include <rex/setting.h>
#include <string>

namespace d3::features {
struct PCSettings final : rex::SettingOwner {
  PCSettings() : SettingOwner("pc") {}
  REX_SETTING(bool, extra_features, false, "Enable the PC options and UI hooks", rex::kInitOnly, rex::kNoSave);
  REX_SETTING(bool, audio_stats, false, "Log audio queue and underrun counters", rex::kInitOnly, rex::kNoSave);
  REX_SETTING(std::string, button_glyphs, "xbox", "Xbox, PlayStation or auto", rex::kInitOnly);
};

PCSettings& Options();
void InitializePC();
void UpdatePC();
void RequestGlyphUpdate();
void ResetTitleFeatures();
}  // namespace d3::features
