#pragma once

// The patched Shadow SDK predates REX_IMPORT. These helpers only call the
// integer/pointer functions used by the PC menus (r3 through r7).
namespace {
template <auto Function>
constexpr auto LegacyMenuCall = [](PPCContext &ctx, uint8_t *base, auto... args) {
  static_assert(sizeof...(args) >= 1 && sizeof...(args) <= 5);
  const auto saved = ctx;
  const uint32_t words[] = {static_cast<uint32_t>(args)...};
  ctx.r3.u64 = words[0];
  if constexpr (sizeof...(args) > 1) ctx.r4.u64 = words[1];
  if constexpr (sizeof...(args) > 2) ctx.r5.u64 = words[2];
  if constexpr (sizeof...(args) > 3) ctx.r6.u64 = words[3];
  if constexpr (sizeof...(args) > 4) ctx.r7.u64 = words[4];
  Function(ctx, base);
  const auto result = ctx.r3.u32;
  ctx = saved;
  return result;
};

constexpr auto InitDescriptor = LegacyMenuCall<D3_FN_option_descriptor_init>;
constexpr auto MakeSelector = LegacyMenuCall<D3_FN_option_descriptor_selector>;
constexpr auto InsertOption = LegacyMenuCall<D3_FN_options_insert>;
constexpr auto SetSelectorIndex = LegacyMenuCall<D3_FN_selector_set_index>;
constexpr auto SelectorControl = LegacyMenuCall<D3_FN_selector_control>;
constexpr auto FindChild = LegacyMenuCall<D3_FN_find_child_node>;
constexpr auto ResolveLabel = LegacyMenuCall<D3_FN_resolve_label>;
constexpr auto MakeString = LegacyMenuCall<D3_FN_string_construct>;
constexpr auto AssignString = LegacyMenuCall<D3_FN_string_assign>;
constexpr auto StringData = LegacyMenuCall<D3_FN_string_c_str>;
constexpr auto OriginalText = LegacyMenuCall<D3_IMP_localized_text>;
} // namespace
