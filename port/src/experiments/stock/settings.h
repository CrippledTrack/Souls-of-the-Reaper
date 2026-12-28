#pragma once

#include <rex/setting.h>
#include <rex/logging/log_category.h>
#include <format>

namespace d3::shadow {
inline rex::SettingOwner& Options() {
  static rex::SettingOwner owner("shadow");
  return owner;
}
void Initialize();
void UpdateWindow();
void Shutdown();
}  // namespace d3::shadow

// The legacy experiment declares each option in its owning source file.
// Keep those declarations, using the stock registry and the shadow.* scope.
#if defined(SOULS_NATIVE_VARIANTS) && defined(SOULS_TITLE_UPDATE)
// Both native hook sets use the settings registered by the Base translation units.
#define SHADOW_OPTION(type, name, value, group, help) extern rex::Setting<type> name
#else
#define SHADOW_OPTION(type, name, value, group, help) \
  rex::Setting<type> name{&d3::shadow::Options(), std::string_view(#name).starts_with("shadow_") \
    ? &(#name)[7] : #name, value, help, rex::kInitOnly, rex::kNoSave}
#endif
#define REXCVAR_DEFINE_BOOL(...) SHADOW_OPTION(bool, __VA_ARGS__)
#define REXCVAR_DEFINE_INT32(...) SHADOW_OPTION(int32_t, __VA_ARGS__)
#define REXCVAR_DEFINE_STRING(...) SHADOW_OPTION(std::string, __VA_ARGS__)
#define REXCVAR_DECLARE(type, name) extern rex::Setting<type> name
#define REXCVAR_GET(name) name.Get()
namespace fmt { using std::format; }
