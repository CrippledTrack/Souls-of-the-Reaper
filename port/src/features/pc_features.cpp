// Optional PC hooks shared by the base disc and verified USA update.
// See port/extra-features.md for the executable and address audit.
#include "diablo3_funcs.h"
#include "diablo3_addresses.h"
#include <rex/kernel/memory_view.h>
#define D3_HOOK(name) REX_HOOK_RAW(D3_##name)
#define D3_ORIGINAL(name) __imp__D3_##name
#define D3_ADDRESS(name) rex::ppc::AddressOf(D3_##name)
#ifdef SOULS_NATIVE_VARIANTS
#include "base/pc_features_version.h"
#include "update/pc_features_version.h"
#define D3_LAYOUT(name) (checks->is_base ? ver::base::name : ver::update::name)
#else
#include "pc_features_version.h"
#define D3_LAYOUT(name) ver::name
#endif
#include "pc_features.h"
#include "pc_features_logic.h"
#include "pc_startup.h"
#ifdef SOULS_SHADOW
#include "experiments/shadow_renderer.h"
#endif
#include <rex/gpu/graphics_system.h>
#include <rex/hid/input_system.h>
#include <rex/path_settings.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cctype>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>

REX_GUEST_GLOBAL(rex::be_u32, OptionsOwner, D3_options_owner);
REX_IMPORT(D3_option_descriptor_init, InitDescriptor, void(u32));
REX_IMPORT(D3_option_descriptor_selector, MakeSelector, void(u32, u32, u32, u32, u32));
REX_IMPORT(D3_options_insert, InsertOption, void(u32, u32));
REX_IMPORT(D3_selector_set_index, SetSelectorIndex, void(u32, u32, u32));
REX_IMPORT(D3_selector_control, SelectorControl, u32(u32));
REX_IMPORT(D3_find_child_node, FindChild, void(u32, u32, u32));
REX_IMPORT(D3_resolve_label, ResolveLabel, u32(u32));
REX_IMPORT(D3_string_construct, MakeString, void(u32, u32));
REX_IMPORT(D3_string_assign, AssignString, void(u32, u32));
REX_IMPORT(D3_string_c_str, StringData, u32(u32));
REX_IMPORT(__imp__D3_selector_count, OriginalCount, u32(u32));
REX_IMPORT(__imp__D3_selector_init, OriginalInit, void(u32, u32));
REX_IMPORT(__imp__D3_selector_changed, OriginalChanged, void(u32));
REX_IMPORT(__imp__D3_localized_text, OriginalText, u32(u32, u32));
REX_IMPORT(__imp__D3_resource_lookup_name, LookupName, u32(u32, u32));
REX_IMPORT(__imp__D3_resource_lookup_pair, LookupPair, u32(u32));

namespace {
constexpr uint32_t kRenderOption = 100;
constexpr uint32_t kWindowOption = 101;
std::atomic<bool> window_save_failed{false};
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
  bool is_base = false;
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
    // RexGlue binds the named globals to the active image before guest code runs.
    static_assert(ver::base::kOptionsOwner != ver::update::kOptionsOwner);
    const auto owner = D3_ADDRESS(options_owner);
    checks->is_base = owner == ver::base::kOptionsOwner;
    if (checks->is_base)
      checks->verified = VerifySignatures(base, ver::base::kCodeSignatures, ver::base::kCodeSignatureCount);
    else if (owner == ver::update::kOptionsOwner)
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
    auto &gpu = REX_GRAPHICS()->GetSettings();
    active_x = gpu.resolution_scale_x.Get();
    active_y = gpu.resolution_scale_y.Get();
    path = REX_PATHS().user_root.Get() / d3::features::kSettingsFile;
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
  rex::ppc::StackFrame stack(ctx, base);
  const auto source = stack.PushString(text).GetGuestAddress();
  if (assign)
    AssignString(ctx, base, destination, source);
  else
    MakeString(ctx, base, destination, source);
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
// the commit has one, and the short commit id (port/basic/pc.cmake reads both from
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

uint32_t ReadOptionsOwner([[maybe_unused]] uint8_t *base) {
  return *OptionsOwner.GetHost();
}

uint32_t CurrentDescriptor(uint8_t *base) {
  const auto owner = ReadOptionsOwner(base);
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
#ifdef SOULS_SHADOW
  return d3::shadow::HasTakenOver();
#else
  return false;
#endif
}

// Both modes always run the game's menu builder before adding rows.
REX_DETOUR(D3_video_options_build, void, (PPCContext &ctx, u32 owner)) {
  original(ctx, owner);
  auto *base = rex::ppc::GetBoundThread().base;
  if (!Active(base))
    return;
  const auto saved = ctx;
  const auto frame = ctx.r1.u32 - 512;
  REX_STORE_U32(frame, ctx.r1.u32);
  ctx.r1.u64 = frame;
  const bool render_option = !ShadowRendererActive();
  for (const auto option : {kRenderOption, kWindowOption}) {
    if (option == kRenderOption && !render_option)
      continue;
    InitDescriptor(ctx, base, frame + 96);
    ConstructText(ctx, base, frame + 160,
                  option == kRenderOption ? kRenderKey : kWindowKey, false);
    ConstructText(ctx, base, frame + 176,
                  option == kRenderOption ? kTooltipKey : kWindowTooltipKey, false);
    MakeSelector(ctx, base, frame + 96, 1, frame + 160, frame + 176, option);
    InsertOption(ctx, base, owner + D3_LAYOUT(video_vector), frame + 96);
  }
  // The constructor consumes both key strings, and insertion consumes the
  // temporary descriptor. Do not destroy those temporaries a second time.
  ctx = saved;
  REXLOG_INFO("PC settings: {} added to Video options",
              render_option ? "render resolution and window mode"
                            : "window mode (render resolution left out: Shadow renderer)");
}

// Custom selector IDs are nonzero. Disabled or unverified titles always
// fall through to the game's original selector implementation.
static uint32_t SelectorOption(uint8_t *base, uint32_t model) {
  if (!Active(base))
    return 0;
  const auto option = REX_LOAD_U32(model + D3_LAYOUT(selector_option_id));
  return option == kRenderOption || option == kWindowOption ? option : 0;
}

static uint32_t SelectedIndex(uint32_t option) {
  return (option == kRenderOption ? settings().selected
                                  : d3::features::SelectedWindowMode()) - 1;
}

static u32 CountRows(u32 model) {
  const auto option = SelectorOption(rex::ppc::GetBoundThread().base, model);
  return option ? (option == kRenderOption ? 3 : 2) : OriginalCount(model);
}
REX_HOOK(D3_selector_count, CountRows);

static void InitSelector(u32 model, u32 control) {
  const auto option = SelectorOption(rex::ppc::GetBoundThread().base, model);
  if (!option)
    return OriginalInit(model, control);
  SetSelectorIndex(control, SelectedIndex(option), 0); // No change callback.
}
REX_HOOK(D3_selector_init, InitSelector);

// Preserve the game's row setup and highlighting before replacing its text.
// The unused second argument still occupies the guest's r4 slot.
REX_DETOUR(D3_selector_row_label, void,
           (PPCContext &ctx, u32 model, u32 arg, u32 row, u32 index)) {
  auto *base = rex::ppc::GetBoundThread().base;
  const auto option = SelectorOption(base, model);
  original(ctx, model, arg, row, index);
  const bool render = option == kRenderOption;
  if (!option || index >= (render ? 3u : 2u) || !SelectorPathValid(base))
    return;
  rex::ppc::StackFrame stack(ctx, base);
  const auto node = stack.Push<std::array<u8, 32>>().GetGuestAddress();
  FindChild(ctx, base, node, row, D3_ADDRESS(selector_text));
  const auto label = ResolveLabel(ctx, base, node);
  if (!label)
    return;
  const auto vtable = REX_LOAD_U32(label);
  if (!vtable)
    return;
  const auto setter = REX_LOAD_U32(vtable + D3_LAYOUT(label_setter_vtable_slot));
  const auto fn = rex::ppc::ResolveFunction(setter);
  if (!fn)
    return;
  const std::string text = render ? std::to_string(index + 1) + "x"
      : std::string(d3::features::WindowModeLabel(index + 1));
  const auto string = stack.PushString(text).GetGuestAddress();
  rex::ppc::Call<void>(ctx, base, *fn, label, string, 0u);
}

static bool ChangeCustomSelector(PPCContext &ctx, uint8_t *base, uint32_t selector) {
  if (!Active(base))
    return false;
  const auto descriptor = CurrentDescriptor(base);
  const auto option = descriptor ? REX_LOAD_U32(descriptor + D3_LAYOUT(descriptor_action_id)) : 0;
  if (option != kRenderOption && option != kWindowOption)
    return false;
  const auto control = SelectorControl(ctx, base, selector);
  const auto index = REX_LOAD_U32(control + D3_LAYOUT(selector_selected_index));
  if (option == kRenderOption && index < 3)
    settings().select(static_cast<int>(index) + 1);
  else if (option == kWindowOption && index < 2)
    window_save_failed = !d3::features::SelectWindowMode(static_cast<int>(index) + 1);
  // Restore the last saved value if saving failed, without another callback.
  SetSelectorIndex(ctx, base, control, SelectedIndex(option), 0);
  const auto owner = ReadOptionsOwner(base);
  if (owner)
    REX_STORE_U32(owner + D3_LAYOUT(options_dirty_flag), 1);
  return true;
}

static void SelectorChanged(u32 selector) {
  const auto thread = rex::ppc::GetBoundThread();
  if (!ChangeCustomSelector(*thread.ctx, thread.base, selector))
    OriginalChanged(selector);
}
REX_HOOK(D3_selector_changed, SelectorChanged);

// The caller owns the guest string. The lookup returns its destination
// address, including when we supply the text without calling the game.
static uint32_t Localize(PPCContext &ctx, uint8_t *base, uint32_t destination, uint32_t key) {
  if (!Active(base))
    return OriginalText(ctx, base, destination, key);
  const auto name = ReadText(base, key, 64);
  if (name == kWindowKey || name == kWindowTooltipKey) {
    const std::string text = name == kWindowKey ? "Window mode"
        : std::string(window_save_failed ? "Could not save setting. " : "") +
          "Choose Windowed or Borderless fullscreen. Applies immediately. "
          "F11 toggles the current mode without changing the saved preference.";
    ConstructText(ctx, base, destination, text, false);
    return destination;
  }
  if (name == kRenderKey || name == kTooltipKey) {
    ConstructText(ctx, base, destination,
                  name == kRenderKey ? settings().title() : settings().tooltip(), false);
    return destination;
  }
  const auto result = OriginalText(ctx, base, destination, key);
  if (name == kAutosaveKey) {
    const auto localized = ReadText(base, StringData(ctx, base, destination), 16384);
    const auto replacement = d3::features::PcAutosaveText(localized);
    if (replacement != localized) {
      ConstructText(ctx, base, destination, replacement, true);
      REXLOG_INFO("PC settings: autosave notice uses PC wording");
    }
  }
  return result;
}

static u32 LocalizedText(u32 destination, u32 key) {
  const auto thread = rex::ppc::GetBoundThread();
  return Localize(*thread.ctx, thread.base, destination, key);
}
REX_HOOK(D3_localized_text, LocalizedText);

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
std::atomic<bool> glyph_learning{false};
std::atomic<bool> glyph_learned{false};
std::atomic<bool> glyph_shared{false};
std::atomic<bool> glyph_update_requested{false};
// Set once the slots are known, then read by UpdateButtonGlyphs.
std::atomic<uint8_t *> glyph_base{nullptr};
std::mutex glyph_mutex;
bool glyph_showing_playstation = false; // guarded by glyph_mutex
bool glyph_auto_stopped = false;        // guarded by glyph_mutex

enum class GlyphStyle { kXbox, kPlayStation, kAuto };

// The pc_button_glyphs cvar: xbox (default), playstation or auto.
GlyphStyle ConfiguredGlyphStyle() {
  static const GlyphStyle style = [] {
    std::string value = d3::features::Options().button_glyphs.Get();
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
  auto *input = REX_INPUT();
  if (!input)
    return std::nullopt;
  auto pad = input->GetPadInfo(0);
  if (!pad || pad->type == rex::hid::PadType::kUnknown)
    return std::nullopt;
  using rex::hid::PadType;
  return pad->type == PadType::kPS3 || pad->type == PadType::kPS4 || pad->type == PadType::kPS5;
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
  rex::ppc::StackFrame stack(ctx, base);
  return LookupName(ctx, base, type, stack.PushString(name).GetGuestAddress());
}

void LearnGlyphIds(PPCContext &ctx, uint8_t *base, uint32_t type,
                   uint32_t name_address, uint32_t font_id) {
  if (type != kGlyphTextureType || ConfiguredGlyphStyle() == GlyphStyle::kXbox ||
      glyph_learned.load(std::memory_order_acquire) || !Active(base) ||
      ReadText(base, name_address, 40) != kGlyphTrigger ||
      glyph_learning.exchange(true, std::memory_order_acq_rel))
    return;
  std::array<std::pair<uint32_t, uint32_t>, std::size(glyph_textures)> resolved{};
  bool font_ok = false;
  for (size_t i = 0; i < std::size(glyph_textures); ++i) {
    const auto &texture = glyph_textures[i];
    const uint32_t xbox_id = texture.xbox_name == kGlyphTrigger
                                 ? font_id
                                 : LookupIdByName(ctx, base, type, texture.xbox_name);
    const uint32_t playstation_id =
        LookupIdByName(ctx, base, type, texture.playstation_name);
    const bool found = xbox_id && playstation_id && xbox_id != playstation_id;
    if (texture.xbox_name == kGlyphTrigger)
      font_ok = found;
    if (found) {
      resolved[i] = {xbox_id, playstation_id};
    } else {
      REXLOG_WARN("PC button glyphs: {} or {} not found; keeping Xbox art",
                  texture.xbox_name, texture.playstation_name);
    }
  }
  {
    const std::lock_guard lock(glyph_mutex);
    for (size_t i = 0; i < std::size(glyph_textures); ++i) {
      glyph_textures[i].xbox_id = resolved[i].first;
      glyph_textures[i].playstation_id = resolved[i].second;
    }
  }
  if (font_ok)
    REXLOG_INFO("PC button glyphs: PlayStation art ready");
  glyph_learned.store(font_ok, std::memory_order_release);
}

void BindGlyphSlots(PPCContext &ctx, uint8_t *base) {
  rex::ppc::StackFrame stack(ctx, base);
  const auto pair = stack.Push<std::array<rex::be_u32, 2>>().GetGuestAddress();
  std::array<std::pair<uint32_t, uint32_t>, std::size(glyph_textures)> ids{};
  {
    const std::lock_guard lock(glyph_mutex);
    for (size_t i = 0; i < std::size(glyph_textures); ++i)
      ids[i] = {glyph_textures[i].xbox_id, glyph_textures[i].playstation_id};
  }
  std::array<std::pair<uint32_t, uint32_t>, std::size(glyph_textures)> slots{};
  for (size_t i = 0; i < std::size(glyph_textures); ++i) {
    if (!ids[i].first)
      continue;
    uint32_t slot[2];
    const uint32_t pair_ids[2] = {ids[i].first, ids[i].second};
    for (int j = 0; j < 2; ++j) {
      REX_STORE_U32(pair, kGlyphTextureType);
      REX_STORE_U32(pair + 4, pair_ids[j]);
      slot[j] = LookupPair(ctx, base, pair);
    }
    slots[i] = {slot[0], slot[1]};
  }
  const std::lock_guard lock(glyph_mutex);
  for (size_t i = 0; i < std::size(glyph_textures); ++i) {
    if (!ids[i].first)
      continue;
    auto &texture = glyph_textures[i];
    if (slots[i].first && slots[i].second) {
      texture.slot = slots[i].first;
      texture.xbox_data = REX_LOAD_U32(slots[i].first + 4);
      texture.playstation_data = REX_LOAD_U32(slots[i].second + 4);
    } else {
      REXLOG_WARN("PC button glyphs: no slot for {}; keeping Xbox art",
                  texture.xbox_name);
    }
  }
  // Defer automatic pad detection until the title is rendering.
  const bool playstation = ConfiguredGlyphStyle() == GlyphStyle::kPlayStation;
  ShowGlyphs(base, playstation);
  glyph_base.store(base, std::memory_order_release);
}
} // namespace

// Preserve the full original result, including sign-extended error values.
// Auxiliary lookups use __imp__ imports so they never re-enter the detour.
REX_DETOUR(D3_resource_lookup_name, u64, (PPCContext &ctx, u32 type, u32 name)) {
  const auto result = original(ctx, type, name);
  if (type == kGlyphTextureType)
    LearnGlyphIds(ctx, rex::ppc::GetBoundThread().base, type, name, static_cast<u32>(result));
  return result;
}

// Use the context form to avoid a thread-local detour lookup on every call.
// Only the first caller after learning the IDs needs a guest stack frame.
REX_DETOUR(D3_resource_lookup_pair, u32, (PPCContext &ctx, u32 pair)) {
  if (glyph_learned.load(std::memory_order_acquire) && !glyph_shared.exchange(true))
    BindGlyphSlots(ctx, rex::ppc::GetBoundThread().base);
  const auto slot = original(ctx, pair);
  // Sample on a guest worker outside glyph_mutex.
  if (glyph_update_requested.load(std::memory_order_relaxed) &&
      glyph_update_requested.exchange(false))
    d3::features::UpdateButtonGlyphs();
  return slot;
}

namespace d3::features {
void RequestGlyphUpdate() {
  if (glyph_base.load(std::memory_order_acquire) && ConfiguredGlyphStyle() == GlyphStyle::kAuto)
    glyph_update_requested = true;
}

// TitleApp can unload and relaunch without restarting the process.
void ResetTitleFeatures() {
  checks.emplace();
  window_save_failed = false;
  const std::lock_guard lock(glyph_mutex);
  glyph_update_requested = false;
  glyph_base = nullptr;
  glyph_learning = false;
  glyph_learned = false;
  glyph_shared = false;
  glyph_auto_stopped = glyph_showing_playstation = false;
  for (auto &texture : glyph_textures)
    texture = {texture.xbox_name, texture.playstation_name};
}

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
