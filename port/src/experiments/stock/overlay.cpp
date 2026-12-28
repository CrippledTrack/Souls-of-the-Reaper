#include "platform.h"
#include "../shadow_overlay.h"
#include <rex/overlay_renderer.h>
#include <rex/ui/ui_system.h>
#include <imgui.h>
#include <algorithm>

namespace d3::shadow::overlay {
namespace {
// The stock SDK supplies ImDrawData only for the duration of RenderOverlays.
// Copy the geometry and texture changes into Shadow's existing Vulkan upload format.
class Recorder final : public rex::IOverlayRenderer {
 public:
  VkExtent2D extent{};
  std::shared_ptr<Frame> frame;
  std::vector<Texture> created;
  std::vector<uint32_t> released;
  uint32_t next_id = 1;

  void UpdateTexture(ImTextureData &src) {
    if (src.Status == ImTextureStatus_OK || src.Status == ImTextureStatus_Destroyed)
      return;
    if (src.TexID != ImTextureID_Invalid)
      released.push_back(uint32_t(src.TexID));
    if (src.Status == ImTextureStatus_WantDestroy) {
      src.SetTexID(ImTextureID_Invalid);
      src.SetStatus(ImTextureStatus_Destroyed);
      return;
    }
    Texture &texture = created.emplace_back();
    texture.width = src.Width;
    texture.height = src.Height;
    texture.id = next_id++;
    texture.linear = true;
    const size_t pixels = size_t(src.Width) * src.Height;
    if (src.BytesPerPixel == 4) {
      texture.rgba.assign(src.Pixels, src.Pixels + pixels * 4);
    } else {
      texture.rgba.assign(pixels * 4, 255);
      for (size_t i = 0; i < pixels; ++i)
        texture.rgba[4 * i + 3] = src.Pixels[i];
    }
    src.SetTexID(texture.id);
    src.SetStatus(ImTextureStatus_OK);
  }

  void RenderOverlays(ImDrawData &data) override {
    if (data.Textures)
      for (auto *texture : *data.Textures)
        UpdateTexture(*texture);
    if (data.DisplaySize.x <= 0 || data.DisplaySize.y <= 0)
      return;
    frame = std::make_shared<Frame>();
    frame->target_width = extent.width;
    frame->target_height = extent.height;
    frame->coordinate_size_inv[0] = 1.f / data.DisplaySize.x;
    frame->coordinate_size_inv[1] = 1.f / data.DisplaySize.y;
    const auto x = [&](float v) { return uint32_t(std::clamp((v - data.DisplayPos.x) /
        data.DisplaySize.x, 0.f, 1.f) * extent.width); };
    const auto y = [&](float v) { return uint32_t(std::clamp((v - data.DisplayPos.y) /
        data.DisplaySize.y, 0.f, 1.f) * extent.height); };
    for (const auto *list : data.CmdLists) {
      const auto vertex = frame->vertices.size();
      const auto index = frame->indices.size();
      for (const auto &v : list->VtxBuffer)
        frame->vertices.push_back({v.pos.x - data.DisplayPos.x, v.pos.y - data.DisplayPos.y,
                                   v.uv.x, v.uv.y, v.col});
      static_assert(sizeof(ImDrawIdx) == sizeof(uint16_t));
      frame->indices.insert(frame->indices.end(), list->IdxBuffer.begin(), list->IdxBuffer.end());
      for (const auto &cmd : list->CmdBuffer) {
        const auto &r = cmd.ClipRect;
        if (cmd.UserCallback || x(r.x) >= x(r.z) || y(r.y) >= y(r.w))
          continue;
        frame->commands.push_back({uint32_t(cmd.GetTexID()), false, true, cmd.ElemCount,
            uint32_t(index + cmd.IdxOffset), int32_t(vertex + cmd.VtxOffset),
            {x(r.x), y(r.y), x(r.z) - x(r.x), y(r.w) - y(r.y)}});
      }
    }
  }
};
thread_local Recorder recorder;
}  // namespace

std::shared_ptr<const Frame> LatestFrame() { return recorder.frame; }
void TakeTextureChanges(std::vector<Texture>& created, std::vector<uint32_t>& released) {
  created.swap(recorder.created);
  released.swap(recorder.released);
}
}  // namespace d3::shadow::overlay

namespace d3::shadow::stock {
void RecordOverlays(VkExtent2D extent) {
  overlay::recorder.extent = extent;
  overlay::recorder.frame.reset();
  REX_UI()->DrawOverlays(overlay::recorder);
}
}  // namespace d3::shadow::stock
