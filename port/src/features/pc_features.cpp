// Optional PC hooks shared by the base disc and verified USA update.
// See port/extra-features.md for the executable and address audit.
#ifdef SOULS_NATIVE_VARIANTS
#include "diablo3_funcs.h"
#include "diablo3_addresses.h"
#include "shared/native_tables.h"
#include "base/pc_features_version.h"
#include "update/pc_features_version.h"
#define D3_HOOK(name) REX_HOOK_RAW(D3_##name)
#define D3_CALL(name) D3_##name
#define D3_ORIGINAL(name) __imp__D3_##name
#define D3_ADDRESS(name) rex::ppc::AddressOf(D3_##name)
#define D3_LAYOUT(name) (d3_guest == &base_tables ? ver::base::name : ver::update::name)
#else
#ifdef SOULS_TITLE_UPDATE
#include "generated/update/diablo3_pch.h"
#else
#include "generated/base/diablo3_pch.h"
#endif
#include "pc_features_version.h"
#define D3_HOOK(name) extern "C" void D3_FN_##name(PPCContext &ctx, uint8_t *base)
#define D3_CALL(name) D3_FN_##name
#define D3_ORIGINAL(name) D3_IMP_##name
#define D3_ADDRESS(name) ver::name
#define D3_LAYOUT(name) ver::name
#endif
#include "pc_features.h"
#include "pc_features_logic.h"
#ifdef SOULS_REXGLUE_016
#include "pc_startup.h"
#include <rex/gpu/graphics_system.h>
#include <rex/hid/input_system.h>
#include <rex/path_settings.h>
#else
#include "render_scale.h"

#include <rex/cvar.h>
#include <rex/input/input_system.h>
#include <rex/runtime.h>
#endif

#include <algorithm>
#include <array>
#include <atomic>
#include <cctype>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>

namespace {
constexpr uint32_t kRenderOption = 100;
constexpr uint32_t kWindowOption = 101;
bool window_save_failed = false;
constexpr std::string_view kWindowKey = "D3PC:WindowMode";
constexpr std::string_view kWindowTooltipKey = "D3PC:WindowModeTooltip";
// Version-specific guest addresses and structure offsets come from the
// generated pc_features_version.h (src/features/versions/<id>.json).
namespace ver = d3::features::version;
constexpr std::string_view kRenderKey = "D3PC:RenderResolution";
constexpr std::string_view kTooltipKey = "D3PC:RenderResolutionTooltip";
constexpr std::string_view kAutosaveKey =
    "ConsoleUI:AutosaveWarningScreenText_XBox360";

// Same masking as scripts/find_feature_addresses.py mask_word: branch targets
// and D/DS-form displacements and immediates vary between builds; li constants,
// the ld/ldu/lwa and std/stdu sub-opcodes and everything else must match.
constexpr uint32_t MaskWord(uint32_t word) {
  const uint32_t op = word >> 26;
  if (op == 18)
    return word & ~0x03FFFFFCu;
  if (op == 16)
    return word & ~0x0000FFFCu;
  if (op == 14 && ((word >> 16) & 31) == 0) // li rD,SIMM
    return word;
  if (op == 58 || op == 62) // DS-form: keep the low two sub-opcode bits
    return word & ~0x0000FFFCu;
  if (op == 7 || op == 8 || op == 10 || op == 11 || op == 12 || op == 13 ||
      op == 14 || op == 15 || (op >= 24 && op <= 29) || (op >= 32 && op <= 55))
    return word & ~0xFFFFu;
  return word;
}

// The profile's hooks are only meaningful if the loaded executable still has
// the code the audit saw at those addresses. Checked once, on first use. A
// signature whose code reads as all zero is treated as unreadable, not wrong.
struct TitleChecks {
  std::once_flag code, selector, format;
  bool verified = false, selector_valid = false, format_valid = false;
};
std::optional<TitleChecks> checks{std::in_place};

bool VerifySignatures(uint8_t *base, const auto &signatures, unsigned count) {
  unsigned unreadable = 0;
  for (unsigned i = 0; i < count; ++i) {
    const auto &signature = signatures[i];
    uint32_t any = 0;
    bool match = true;
    for (uint32_t j = 0; j < signature.count; ++j) {
      const uint32_t word = REX_LOAD_U32(signature.address + j * 4);
      any |= word;
      match = match && MaskWord(word) == signature.words[j];
    }
    if (!any)
      ++unreadable;
    if (any && !match) {
      REXLOG_WARN("PC features: code at {:#x} does not match the "
                  "expected build; extra features disabled",
                  signature.address);
      return false;
    }
  }
  REXLOG_INFO("PC features: {} code signatures verified, {} unreadable",
              count - unreadable, unreadable);
  return true;
}

bool CodeVerified(uint8_t *base) {
  std::call_once(checks->code, [base] {
#ifdef SOULS_NATIVE_VARIANTS
    if (d3_guest == &base_tables)
      checks->verified = VerifySignatures(base, ver::base::kCodeSignatures, ver::base::kCodeSignatureCount);
    else if (d3_guest == &update_tables)
      checks->verified = VerifySignatures(base, ver::update::kCodeSignatures, ver::update::kCodeSignatureCount);
#else
    checks->verified = VerifySignatures(base, ver::kCodeSignatures, ver::kCodeSignatureCount);
#endif
  });
  return checks->verified;
}

bool Active(uint8_t *base) {
  return d3::features::Enabled() && CodeVerified(base);
}

struct Settings {
  int active_x, active_y, selected;
  bool save_failed = false;
  std::filesystem::path path;

  Settings() {
#ifdef SOULS_REXGLUE_016
    auto &gpu = REX_GRAPHICS()->GetSettings();
    active_x = gpu.resolution_scale_x.Get();
    active_y = gpu.resolution_scale_y.Get();
    path = REX_PATHS().user_root.Get() / d3::features::kSettingsFile;
#else
    const auto active = d3::ConfiguredRenderScale();
    active_x = active.x;
    active_y = active.y;
    // Use the resolved directory when the executable is launched directly too.
    path = rex::Runtime::instance()->user_data_root() / d3::features::kSettingsFile;
#endif
    selected = d3::features::ReadRenderScale(path, std::clamp(active_x, 1, 3));
  }

  std::string title() const {
    return "Render resolution (restart required)";
  }

  std::string tooltip() const {
    return std::string(save_failed ? "Could not save setting. " : "") +
           "Use left/right to select 1x, 2x, or 3x internal rendering scale. "
           "Current: " +
           std::to_string(active_x) + "x" + std::to_string(active_y) +
           ". Saved: " + std::to_string(selected) +
           "x. Close and relaunch the game to apply. Higher scales use more "
           "GPU memory and processing.";
  }

  void select(int next) {
    if (next < 1 || next > 3 || next == selected)
      return;
    try {
      d3::features::SaveRenderScale(path, next);
      selected = next;
      save_failed = false;
      REXLOG_INFO("PC settings: saved render resolution {}x; restart required",
                  selected);
    } catch (const std::exception &error) {
      save_failed = true;
      REXLOG_ERROR("PC settings: {}", error.what());
    }
  }
};

Settings &settings() {
  static Settings value;
  return value;
}

// Guest strings own their storage. Use the guest API for
// construction/assignment.
void ConstructText(PPCContext &ctx, uint8_t *base, uint32_t destination,
                   std::string_view text, bool assign) {
  const auto previous = ctx.r1.u64;
  const auto frame =
      ctx.r1.u32 - ((static_cast<uint32_t>(text.size()) + 96) & ~15u);
  REX_STORE_U32(frame, ctx.r1.u32);
  for (uint32_t i = 0; i <= text.size(); ++i) {
    REX_STORE_U8(frame + 80 + i, i == text.size() ? 0 : text[i]);
  }
  ctx.r1.u64 = frame;
  ctx.r3.u64 = destination;
  ctx.r4.u64 = frame + 80;
  if (assign)
    D3_CALL(string_assign)(ctx, base);
  else
    D3_CALL(string_construct)(ctx, base);
  ctx.r1.u64 = previous;
}

std::string ReadText(uint8_t *base, uint32_t address, unsigned limit) {
  if (!address)
    return {};
  std::string result;
  for (unsigned i = 0; i < limit; ++i) {
    const auto byte = REX_LOAD_U8(address + i);
    if (!byte)
      return result;
    result.push_back(static_cast<char>(byte));
  }
  return {}; // Leave unterminated text untouched.
}

// The selector label hook feeds D3_ADDRESS(selector_text) to the game as a node name.
// Confirm the guest string is what we expect so an unrecognised build loses
// only the custom selector labels instead of misbehaving.
bool SelectorPathValid(uint8_t *base) {
  std::call_once(checks->selector, [base] {
    const bool ok = ReadText(base, D3_ADDRESS(selector_text), 32) == "SelectorTemplateText";
    if (!ok)
      REXLOG_WARN("PC features: unexpected guest data at {:#x}; custom "
                  "selector labels disabled for this build",
                  D3_ADDRESS(selector_text));
    checks->selector_valid = ok;
  });
  return checks->selector_valid;
}

// The start-screen hook only appends " + Extras" after a "%s" format call.
bool VersionFormatValid(uint8_t *base) {
  std::call_once(checks->format, [base] {
    const bool ok = ReadText(base, D3_ADDRESS(version_format), 8) == "%s";
    if (!ok)
      REXLOG_WARN("PC features: unexpected guest data at {:#x}; version label "
                  "suffix disabled for this build",
                  D3_ADDRESS(version_format));
    checks->format_valid = ok;
  });
  return checks->format_valid;
}

// " + Extras", then the source this build was compiled from: its release tag when
// the commit has one, and the short commit id (port/CMakeLists.txt reads both from
// git when configuring; either is empty when unknown).
std::string ExtrasLabel() {
#ifndef SOULS_BUILD_TAG
#define SOULS_BUILD_TAG ""
#endif
#ifndef SOULS_BUILD_COMMIT
#define SOULS_BUILD_COMMIT ""
#endif
  const std::string tag = SOULS_BUILD_TAG, commit = SOULS_BUILD_COMMIT;
  std::string label = " + Extras";
  if (!tag.empty() && !commit.empty())
    label += " " + tag + " (" + commit + ")";
  else if (!tag.empty() || !commit.empty())
    label += " (" + (tag.empty() ? commit : tag) + ")";
  return label;
}

uint32_t CurrentDescriptor(uint8_t *base) {
  const auto owner = REX_LOAD_U32(D3_ADDRESS(options_owner));
  if (!owner)
    return 0;
  const auto vector = REX_LOAD_U32(owner + D3_LAYOUT(active_descriptor_vector));
  const auto index = REX_LOAD_U32(owner + D3_LAYOUT(active_descriptor_index));
  if (!vector || index >= REX_LOAD_U32(vector + 8))
    return 0;
  // The vector stores its big-endian data pointer in the low word of a u64.
  const auto data = static_cast<uint32_t>(REX_LOAD_U64(vector));
  return data ? data + index * D3_LAYOUT(descriptor_stride) : 0;
}
} // namespace

// The start screen formats the original build string into a 1024-byte buffer
// before passing it to Root.NormalLayer.ConsoleStart_main.LayoutRoot.Version.
// Match that call site and its "%s" format; all other formatting stays intact.
D3_HOOK(version_format_call) {
  if (!Active(base)) {
    D3_ORIGINAL(version_format_call)(ctx, base);
    return;
  }
  const bool start_version = ctx.lr == D3_ADDRESS(version_call_return) &&
                             ctx.r4.u32 == D3_ADDRESS(version_format) &&
                             VersionFormatValid(base);
  const auto destination = ctx.r3.u32;
  D3_ORIGINAL(version_format_call)(ctx, base);
  if (!start_version)
    return;
  const std::string suffix = ExtrasLabel();
  const auto text = ReadText(base, destination, 1024);
  if (text.empty() || text.ends_with(suffix) ||
      text.size() + suffix.size() >= 1024)
    return;
  for (uint32_t i = 0; i < suffix.size(); ++i)
    REX_STORE_U8(destination + static_cast<uint32_t>(text.size()) + i, suffix[i]);
  REX_STORE_U8(destination + static_cast<uint32_t>(text.size() + suffix.size()), 0);
}

// The Shadow renderer draws at its own resolution (--shadow_render_height), so the
// render-scale option would do nothing there: it is left out of the menu.
bool ShadowRendererActive() {
#ifdef SOULS_REXGLUE_016
  return false;
#else
  return rex::cvar::GetFlagByName("shadow_renderer_only") == "true";
#endif
}

// Strong definitions override only these weak generated aliases when linked.
// Each hook hands straight back to the original function unless the
// `extra_features` cvar is set, so one binary serves both modes.
D3_HOOK(video_options_build) {
  if (!Active(base)) {
    D3_ORIGINAL(video_options_build)(ctx, base);
    return;
  }
  const auto owner = ctx.r3.u32;
  D3_ORIGINAL(video_options_build)(ctx, base);
  const auto saved = ctx;
  const auto frame = ctx.r1.u32 - 512;
  REX_STORE_U32(frame, ctx.r1.u32);
  ctx.r1.u64 = frame;
  const bool render_option = !ShadowRendererActive();
  for (const auto option : {kRenderOption, kWindowOption}) {
    if (option == kRenderOption && !render_option)
      continue;
    ctx.r3.u64 = frame + 96;
    D3_CALL(option_descriptor_init)(ctx, base);
    ConstructText(ctx, base, frame + 160,
                  option == kRenderOption ? kRenderKey : kWindowKey, false);
    ConstructText(ctx, base, frame + 176,
                  option == kRenderOption ? kTooltipKey : kWindowTooltipKey, false);
    ctx.r3.u64 = frame + 96;
    ctx.r4.u64 = 1; // Native left/right selector.
    ctx.r5.u64 = frame + 160;
    ctx.r6.u64 = frame + 176;
    ctx.r7.u64 = option;
    D3_CALL(option_descriptor_selector)(ctx, base);
    ctx.r3.u64 = owner + D3_LAYOUT(video_vector);
    ctx.r4.u64 = frame + 96;
    D3_CALL(options_insert)(ctx, base);
  }
  // The constructor consumes both key strings, and insertion consumes the
  // temporary descriptor. Do not destroy those temporaries a second time.
  ctx = saved;
  REXLOG_INFO("PC settings: {} added to Video options",
              render_option ? "render resolution and window mode"
                            : "window mode (render resolution left out: Shadow renderer)");
}

// Selector model: option ID at +4, count in vtable slot 0.
D3_HOOK(selector_count) {
  if (!Active(base)) {
    D3_ORIGINAL(selector_count)(ctx, base);
    return;
  }
  const auto option = REX_LOAD_U32(ctx.r3.u32 + D3_LAYOUT(selector_option_id));
  if (option == kRenderOption || option == kWindowOption) {
    ctx.r3.u64 = option == kRenderOption ? 3 : 2;
    return;
  }
  D3_ORIGINAL(selector_count)(ctx, base);
}

D3_HOOK(selector_init) {
  if (!Active(base)) {
    D3_ORIGINAL(selector_init)(ctx, base);
    return;
  }
  const auto option = REX_LOAD_U32(ctx.r3.u32 + D3_LAYOUT(selector_option_id));
  if (option != kRenderOption && option != kWindowOption) {
    D3_ORIGINAL(selector_init)(ctx, base);
    return;
  }
  const auto saved = ctx;
  ctx.r3 = saved.r4; // Resolved native selector control.
  ctx.r4.u64 = (option == kRenderOption ? settings().selected
                  : d3::features::SelectedWindowMode()) - 1;
  ctx.r5.u64 = 0; // Initialize without firing the change callback.
  D3_CALL(selector_set_index)(ctx, base);
  ctx = saved;
}

D3_HOOK(selector_row_label) {
  if (!Active(base)) {
    D3_ORIGINAL(selector_row_label)(ctx, base);
    return;
  }
  const auto option = REX_LOAD_U32(ctx.r3.u32 + D3_LAYOUT(selector_option_id));
  const bool render = option == kRenderOption;
  const bool window = option == kWindowOption;
  const auto row = ctx.r5.u32;
  const auto index = ctx.r6.u32;
  // Preserve the game's selection highlighting and normal row setup.
  D3_ORIGINAL(selector_row_label)(ctx, base);
  if ((!render && !window) || index >= (render ? 3u : 2u))
    return;
  if (!SelectorPathValid(base))
    return;
  const auto saved = ctx;
  const auto frame = ctx.r1.u32 - 256;
  REX_STORE_U32(frame, ctx.r1.u32);
  ctx.r1.u64 = frame;
  ctx.r3.u64 = frame + 80;
  ctx.r4.u64 = row;
  ctx.r5.u64 = D3_ADDRESS(selector_text); // "SelectorTemplateText".
  D3_CALL(find_child_node)(ctx, base);
  ctx.r3.u64 = frame + 80;
  D3_CALL(resolve_label)(ctx, base);
  const auto label = ctx.r3.u32;
  const auto setter = REX_LOAD_U32(REX_LOAD_U32(label) + D3_LAYOUT(label_setter_vtable_slot));
  const std::string text = render ? std::to_string(index + 1) + "x"
      : std::string(d3::features::WindowModeLabel(index + 1));
  for (uint32_t i = 0; i <= text.size(); ++i)
    REX_STORE_U8(frame + 112 + i, i == text.size() ? 0 : text[i]);
  ctx.r3.u64 = label;
  ctx.r4.u64 = frame + 112;
  ctx.r5.u64 = 0;
#ifdef SOULS_NATIVE_VARIANTS
  // Resolve through the loaded image without importing either variant's bounds.
  rex::ppc::ResolveFunction(setter)(ctx, base);
#else
  REX_CALL_INDIRECT_FUNC(setter);
#endif
  ctx = saved;
}

D3_HOOK(selector_changed) {
  if (!Active(base)) {
    D3_ORIGINAL(selector_changed)(ctx, base);
    return;
  }
  const auto descriptor = CurrentDescriptor(base);
  const auto option = descriptor ? REX_LOAD_U32(descriptor + D3_LAYOUT(descriptor_action_id)) : 0;
  if (option != kRenderOption && option != kWindowOption) {
    D3_ORIGINAL(selector_changed)(ctx, base);
    return;
  }
  const auto saved = ctx;
  D3_CALL(selector_control)(ctx, base);
  const auto control = ctx.r3.u32;
  const auto index = REX_LOAD_U32(control + D3_LAYOUT(selector_selected_index));
  if (option == kRenderOption && index < 3)
    settings().select(static_cast<int>(index) + 1);
  else if (option == kWindowOption && index < 2)
    window_save_failed = !d3::features::SelectWindowMode(static_cast<int>(index) + 1);
  // Restore the last saved value if saving failed, without another callback.
  ctx.r3.u64 = control;
  ctx.r4.u64 = (option == kRenderOption ? settings().selected
                  : d3::features::SelectedWindowMode()) - 1;
  ctx.r5.u64 = 0;
  D3_CALL(selector_set_index)(ctx, base);
  const auto owner = REX_LOAD_U32(D3_ADDRESS(options_owner));
  if (owner)
    REX_STORE_U32(owner + D3_LAYOUT(options_dirty_flag), 1); // Mark the options model dirty.
  ctx = saved;
}

D3_HOOK(localized_text) {
  if (!Active(base)) {
    D3_ORIGINAL(localized_text)(ctx, base);
    return;
  }
  const auto name = ReadText(base, ctx.r4.u32, 64);
  const auto destination = ctx.r3.u32;
  if (name == kWindowKey || name == kWindowTooltipKey) {
    const auto saved = ctx;
    const std::string text = name == kWindowKey ? "Window mode"
        : std::string(window_save_failed ? "Could not save setting. " : "") +
          "Choose Windowed or Borderless fullscreen. Applies immediately. "
          "F11 toggles the current mode without changing the saved preference.";
    ConstructText(ctx, base, destination, text, false);
    ctx = saved;
    ctx.r3.u64 = destination;
    return;
  }
  if (name == kRenderKey || name == kTooltipKey) {
    const auto saved = ctx;
    ConstructText(
        ctx, base, destination,
        name == kRenderKey ? settings().title() : settings().tooltip(), false);
    ctx = saved;
    ctx.r3.u64 = destination;
    return;
  }
  D3_ORIGINAL(localized_text)(ctx, base);
  if (name != kAutosaveKey)
    return;
  const auto saved = ctx;
  ctx.r3.u64 = destination;
  D3_CALL(string_c_str)(ctx, base);
  const auto localized = ReadText(base, ctx.r3.u32, 16384);
  const auto replacement = d3::features::PcAutosaveText(localized);
  if (replacement != localized) {
    ConstructText(ctx, base, destination, replacement, true);
    REXLOG_INFO("PC settings: autosave notice uses PC wording");
  }
  ctx = saved;
}

// Button glyphs. UI textures are referenced by handle {type, id}; the
// PlayStation versions in the CPKs are separate resources, so each Xbox slot is
// pointed at the PlayStation slot's data. The name lookup learns the ids when the
// glyph font is registered at startup (the controller picture is only referenced
// from UI data, so its ids are looked up by name here too); the next {type, id}
// lookup swaps the slot data. Rewriting ids per call site left load tracking
// waiting on the Xbox id and froze the game.
//
// The PS3 sheet is used because its icon order matches the Xbox sheet the game's
// UI was built for. The PS4 sheet in this build is out of order (START and BACK
// show the wrong buttons, the D-pad and sticks are shifted). The PS3 and PS4
// controller layout screens are not used: PS4 crashes this build, and PS3 opens
// with no picture and wrong icons for the sticks, D-pad and START/SELECT.
//
// With pc_button_glyphs=auto both sets are learned the same way, and the Xbox
// slots are pointed at whichever data matches the pad player 1 last used
// (UpdateButtonGlyphs, about once a second). Only the two data pointers the
// slots already held are ever written, and a slot that no longer holds the
// pointer written last (the game reloaded it) ends automatic switching.
namespace {
constexpr uint32_t kGlyphTextureType = 44;
constexpr std::string_view kGlyphTrigger = "2DUIFontIcons_XBOX";
struct GlyphTexture {
  std::string_view xbox_name;
  std::string_view playstation_name;
  uint32_t xbox_id = 0;
  uint32_t playstation_id = 0;
  uint32_t slot = 0;              // the Xbox slot {handle, data, flags}
  uint32_t xbox_data = 0;         // data pointers each slot held when learned
  uint32_t playstation_data = 0;
};
GlyphTexture glyph_textures[] = {
    {"2DUIFontIcons_XBOX", "2DUIFontIcons_PS3"},
    {"2DUIConsoleController_XBOX", "2DUIConsoleController_PS3"},
};
std::atomic<bool> glyph_learned{false};
std::atomic<bool> glyph_shared{false};
#ifdef SOULS_REXGLUE_016
std::atomic<bool> glyph_update_requested{false};
#endif
// Set once the slots are known, then read by UpdateButtonGlyphs.
std::atomic<uint8_t *> glyph_base{nullptr};
std::mutex glyph_mutex;
bool glyph_showing_playstation = false; // guarded by glyph_mutex
bool glyph_auto_stopped = false;        // guarded by glyph_mutex

enum class GlyphStyle { kXbox, kPlayStation, kAuto };

// The pc_button_glyphs cvar: xbox (default), playstation or auto.
GlyphStyle ConfiguredGlyphStyle() {
  static const GlyphStyle style = [] {
#ifdef SOULS_REXGLUE_016
    std::string value = d3::features::Options().button_glyphs.Get();
#else
    std::string value = rex::cvar::GetFlagByName("pc_button_glyphs");
#endif
    for (auto &c : value)
      c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    if (value == "playstation" || value == "ps3")
      return GlyphStyle::kPlayStation;
    if (value == "auto")
      return GlyphStyle::kAuto;
    if (!value.empty() && value != "xbox")
      REXLOG_WARN("PC button glyphs: unknown style '{}'; use xbox, playstation "
                  "or auto",
                  value);
    return GlyphStyle::kXbox;
  }();
  return style;
}

// Whether player 1's last-used pad is a PlayStation pad; nothing until a pad
// (or the keyboard, which counts as Xbox) has been seen.
std::optional<bool> PlayerOneUsesPlayStationPad() {
#ifdef SOULS_REXGLUE_016
  auto *input = REX_INPUT();
  if (!input)
    return std::nullopt;
  auto pad = input->GetPadInfo(0);
  if (!pad || pad->type == rex::hid::PadType::kUnknown)
    return std::nullopt;
  using rex::hid::PadType;
  return pad->type == PadType::kPS3 || pad->type == PadType::kPS4 || pad->type == PadType::kPS5;
#else
  auto *runtime = rex::Runtime::instance();
  auto *input = runtime ? static_cast<rex::input::InputSystem *>(
                              runtime->input_system())
                        : nullptr;
  if (!input)
    return std::nullopt;
  switch (input->ActivePadFamily(0)) {
  case rex::input::InputSystem::PadFamily::kPlayStation:
    return true;
  case rex::input::InputSystem::PadFamily::kXbox:
    return false;
  default:
    return std::nullopt;
  }
#endif
}

// Points the learned Xbox slots at one set of glyph data. Caller holds
// glyph_mutex.
void ShowGlyphs(uint8_t *base, bool playstation) {
  if (glyph_auto_stopped || playstation == glyph_showing_playstation)
    return;
  for (const auto &texture : glyph_textures) {
    if (!texture.slot)
      continue;
    const auto shown = glyph_showing_playstation ? texture.playstation_data
                                                 : texture.xbox_data;
    if (REX_LOAD_U32(texture.slot + 4) != shown) {
      glyph_auto_stopped = true;
      REXLOG_WARN("PC button glyphs: {} was reloaded; automatic switching off",
                  texture.xbox_name);
      return;
    }
  }
  for (const auto &texture : glyph_textures) {
    if (texture.slot)
      REX_STORE_U32(texture.slot + 4, playstation ? texture.playstation_data
                                                  : texture.xbox_data);
  }
  glyph_showing_playstation = playstation;
  REXLOG_INFO("PC button glyphs: showing {} prompts",
              playstation ? "PlayStation" : "Xbox");
}

// Calls the guest name lookup with a name written to the guest stack.
uint32_t LookupIdByName(PPCContext &ctx, uint8_t *base, uint32_t type,
                        std::string_view name) {
  const auto saved = ctx;
  const auto frame = ctx.r1.u32 - 256;
  REX_STORE_U32(frame, ctx.r1.u32);
  for (uint32_t i = 0; i <= name.size(); ++i)
    REX_STORE_U8(frame + 80 + i, i == name.size() ? 0 : name[i]);
  ctx.r1.u64 = frame;
  ctx.r3.u64 = type;
  ctx.r4.u64 = frame + 80;
  D3_ORIGINAL(resource_lookup_name)(ctx, base);
  const auto id = ctx.r3.u32;
  ctx = saved;
  return id;
}
} // namespace

// r3 resource type, r4 NUL-terminated name; returns the resource id in r3.
D3_HOOK(resource_lookup_name) {
  const auto type = ctx.r3.u32;
  const auto name_address = ctx.r4.u32;
  D3_ORIGINAL(resource_lookup_name)(ctx, base);
  if (type != kGlyphTextureType || ConfiguredGlyphStyle() == GlyphStyle::kXbox ||
      glyph_learned.load(std::memory_order_acquire) || !Active(base) ||
      ReadText(base, name_address, 40) != kGlyphTrigger)
    return;
  const auto font_id = ctx.r3.u32;
  bool font_ok = false;
  for (auto &texture : glyph_textures) {
    texture.xbox_id = texture.xbox_name == kGlyphTrigger
                          ? font_id
                          : LookupIdByName(ctx, base, type, texture.xbox_name);
    texture.playstation_id =
        LookupIdByName(ctx, base, type, texture.playstation_name);
    const bool found = texture.xbox_id && texture.playstation_id &&
                       texture.xbox_id != texture.playstation_id;
    if (texture.xbox_name == kGlyphTrigger)
      font_ok = found;
    if (!found) {
      texture.xbox_id = 0;
      REXLOG_WARN("PC button glyphs: {} or {} not found; keeping Xbox art",
                  texture.xbox_name, texture.playstation_name);
    }
  }
  if (font_ok)
    REXLOG_INFO("PC button glyphs: PlayStation art ready");
  glyph_learned.store(font_ok, std::memory_order_release);
}

// r3 points at {type, id}; returns the resource slot {handle, data, flags}.
// Called constantly from several threads, so the common case is one atomic load.
D3_HOOK(resource_lookup_pair) {
  if (glyph_learned.load(std::memory_order_acquire) &&
      !glyph_shared.exchange(true)) {
    const auto saved = ctx;
    const auto frame = ctx.r1.u32 - 256;
    REX_STORE_U32(frame, ctx.r1.u32);
    ctx.r1.u64 = frame;
    const std::lock_guard lock(glyph_mutex);
    for (auto &texture : glyph_textures) {
      if (!texture.xbox_id)
        continue;
      uint32_t slot[2];
      const uint32_t ids[2] = {texture.xbox_id, texture.playstation_id};
      for (int i = 0; i < 2; ++i) {
        REX_STORE_U32(frame + 80, kGlyphTextureType);
        REX_STORE_U32(frame + 84, ids[i]);
        ctx.r3.u64 = frame + 80;
        D3_ORIGINAL(resource_lookup_pair)(ctx, base);
        slot[i] = ctx.r3.u32;
      }
      if (slot[0] && slot[1]) {
        texture.slot = slot[0];
        texture.xbox_data = REX_LOAD_U32(slot[0] + 4);
        texture.playstation_data = REX_LOAD_U32(slot[1] + 4);
      } else {
        REXLOG_WARN("PC button glyphs: no slot for {}; keeping Xbox art",
                    texture.xbox_name);
      }
    }
    ctx = saved;
#ifdef SOULS_REXGLUE_016
    // Defer automatic pad detection until the title is rendering.
    const bool playstation = ConfiguredGlyphStyle() == GlyphStyle::kPlayStation;
#else
    // auto starts on the pad player 1 already used, else on Xbox prompts.
    const bool playstation =
        ConfiguredGlyphStyle() == GlyphStyle::kPlayStation ||
        PlayerOneUsesPlayStationPad().value_or(false);
#endif
    ShowGlyphs(base, playstation);
    glyph_base.store(base, std::memory_order_release);
  }
  D3_ORIGINAL(resource_lookup_pair)(ctx, base);
#ifdef SOULS_REXGLUE_016
  // Pad reads can hold the SDK input mutex while SDL waits for the UI thread.
  // Sample on a guest worker, never on the UI thread or under glyph_mutex.
  if (glyph_update_requested.load(std::memory_order_relaxed) &&
      glyph_update_requested.exchange(false))
    d3::features::UpdateButtonGlyphs();
#endif
}

namespace d3::features {
#ifdef SOULS_REXGLUE_016
void RequestGlyphUpdate() {
  if (glyph_base.load(std::memory_order_acquire) && ConfiguredGlyphStyle() == GlyphStyle::kAuto)
    glyph_update_requested = true;
}

// TitleApp can unload and relaunch without restarting the process.
void ResetTitleFeatures() {
  checks.emplace();
  const std::lock_guard lock(glyph_mutex);
  glyph_update_requested = false;
  glyph_base = nullptr;
  glyph_learned = false;
  glyph_shared = false;
  glyph_auto_stopped = glyph_showing_playstation = false;
  for (auto &texture : glyph_textures)
    texture = {texture.xbox_name, texture.playstation_name};
}
#endif

void UpdateButtonGlyphs() {
  if (ConfiguredGlyphStyle() != GlyphStyle::kAuto)
    return;
  uint8_t *base = glyph_base.load(std::memory_order_acquire);
  const auto playstation = PlayerOneUsesPlayStationPad();
  if (!base || !playstation)
    return;
  const std::lock_guard lock(glyph_mutex);
  ShowGlyphs(base, *playstation);
}
} // namespace d3::features
