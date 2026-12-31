// SPG2 texture cell overlay loader (same binary format as SanctuaryPort).
//
// SOTR_GLYPH_ATLAS=<file>[;<file>...] names .spg files whose cells overwrite
// matching textures after untiling/upload. Only the listed cells change; the
// rest of the texture stays the game's.
//
// Binary layout (little-endian):
//   "SPG2", u32 width, u32 height, u32 vk_format, u64 guest_crc32 (0 = any),
//   u32 cell_count; per cell: u32 mip, u32 x, u32 y, u32 w, u32 h, then
//   linear row-by-row block/texel data.
#pragma once

#include <array>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <string>
#include <string_view>
#include <vector>

namespace d3::glyphs {

struct Cell {
  uint32_t mip = 0;
  uint32_t x = 0, y = 0, w = 0, h = 0;
  std::vector<uint8_t> data;
};

struct Atlas {
  uint32_t width = 0, height = 0;
  uint32_t vk_format = 0;
  uint64_t guest_crc32 = 0;
  std::vector<Cell> cells;
  std::string path;
};

struct FormatLayout {
  uint32_t block = 0;            // 1 for uncompressed, 4 for BC
  uint32_t bytes_per_block = 0;  // 2, 4, 8, or 16
};

inline FormatLayout LayoutForVkFormat(uint32_t vk_format) {
  // VK_FORMAT_BC1_RGB_UNORM_BLOCK (131) .. VK_FORMAT_BC7_SRGB_BLOCK (146)
  if (vk_format >= 131 && vk_format <= 146) {
    const bool half = vk_format <= 134 || (vk_format >= 139 && vk_format <= 140);
    return {4, half ? 8u : 16u};
  }
  // R4G4B4A4..A1R5G5B5 (16-bit)
  if (vk_format >= 12 && vk_format <= 22)
    return {1, 2};
  // R8G8B8A8 / B8G8R8A8 (32-bit)
  if (vk_format >= 37 && vk_format <= 50)
    return {1, 4};
  return {};
}

inline size_t CellBytes(uint32_t vk_format, uint32_t w, uint32_t h) {
  const FormatLayout layout = LayoutForVkFormat(vk_format);
  if (!layout.block || (w % layout.block) != 0 || (h % layout.block) != 0)
    return 0;
  return size_t(w / layout.block) * size_t(h / layout.block) * layout.bytes_per_block;
}

inline uint32_t Crc32(const uint8_t *data, size_t size) {
  static const std::array<uint32_t, 256> table = [] {
    std::array<uint32_t, 256> t{};
    for (uint32_t i = 0; i < 256; ++i) {
      uint32_t c = i;
      for (int bit = 0; bit < 8; ++bit)
        c = (c & 1u) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
      t[i] = c;
    }
    return t;
  }();
  uint32_t crc = 0xFFFFFFFFu;
  for (size_t i = 0; i < size; ++i)
    crc = table[(crc ^ data[i]) & 0xFFu] ^ (crc >> 8);
  return crc ^ 0xFFFFFFFFu;
}

inline bool LoadFile(const std::filesystem::path &path, Atlas &out) {
  std::ifstream file(path, std::ios::binary);
  if (!file)
    return false;
  char magic[4]{};
  uint32_t head[3]{};
  uint64_t hash = 0;
  uint32_t count = 0;
  file.read(magic, 4);
  file.read(reinterpret_cast<char *>(head), sizeof(head));
  file.read(reinterpret_cast<char *>(&hash), sizeof(hash));
  file.read(reinterpret_cast<char *>(&count), sizeof(count));
  if (!file || std::memcmp(magic, "SPG2", 4) != 0 || count >= 4096)
    return false;
  out.width = head[0];
  out.height = head[1];
  out.vk_format = head[2];
  out.guest_crc32 = hash;
  out.cells.clear();
  out.cells.reserve(count);
  for (uint32_t i = 0; i < count; ++i) {
    uint32_t r[5]{};
    file.read(reinterpret_cast<char *>(r), sizeof(r));
    const size_t bytes = file ? CellBytes(out.vk_format, r[3], r[4]) : 0;
    if (!file || !bytes || r[1] + r[3] > out.width || r[2] + r[4] > out.height)
      return false;
    Cell c{r[0], r[1], r[2], r[3], r[4], std::vector<uint8_t>(bytes)};
    file.read(reinterpret_cast<char *>(c.data.data()), static_cast<std::streamsize>(bytes));
    if (!file)
      return false;
    out.cells.push_back(std::move(c));
  }
  out.path = path.string();
  return true;
}

inline const std::vector<Atlas> &LoadedAtlases() {
  static const std::vector<Atlas> atlases = [] {
    std::vector<Atlas> list;
    const char *env = std::getenv("SOTR_GLYPH_ATLAS");
    std::string_view rest = env ? env : "";
    while (!rest.empty()) {
      const size_t cut = rest.find(';');
      const std::string_view item = rest.substr(0, cut);
      rest = cut == std::string_view::npos ? std::string_view{} : rest.substr(cut + 1);
      if (item.empty())
        continue;
      Atlas atlas;
      if (LoadFile(std::filesystem::path(item), atlas))
        list.push_back(std::move(atlas));
    }
    return list;
  }();
  return atlases;
}

// Overwrites matching cells in an already-untiled 2D texture buffer.
inline bool PatchLinear(uint32_t width, uint32_t height, uint32_t vk_format,
                        const uint8_t *guest_bytes, size_t guest_size,
                        const std::vector<uint32_t> &level_offsets,
                        std::vector<uint8_t> &linear_data, uint32_t levels) {
  const auto &atlases = LoadedAtlases();
  if (atlases.empty())
    return false;
  const FormatLayout layout = LayoutForVkFormat(vk_format);
  if (!layout.block)
    return false;
  bool crc_ready = false;
  uint32_t crc = 0;
  for (const Atlas &atlas : atlases) {
    if (atlas.width != width || atlas.height != height || atlas.vk_format != vk_format)
      continue;
    if (atlas.guest_crc32) {
      if (!crc_ready) {
        crc = Crc32(guest_bytes, guest_size);
        crc_ready = true;
      }
      if (crc != atlas.guest_crc32)
        continue;
    }
    for (const Cell &cell : atlas.cells) {
      if (cell.mip >= levels || cell.mip >= level_offsets.size())
        continue;
      const uint32_t mip_w = std::max(width >> cell.mip, 1u);
      const uint32_t blocks_w = (mip_w + layout.block - 1) / layout.block;
      const uint32_t cx = cell.x / layout.block;
      const uint32_t cy = cell.y / layout.block;
      const uint32_t cw = cell.w / layout.block;
      const uint32_t ch = cell.h / layout.block;
      const size_t row_bytes = size_t(cw) * layout.bytes_per_block;
      const size_t mip_base = level_offsets[cell.mip];
      for (uint32_t row = 0; row < ch; ++row) {
        const size_t dst = mip_base + (size_t(cy + row) * blocks_w + cx) * layout.bytes_per_block;
        if (dst + row_bytes <= linear_data.size())
          std::memcpy(linear_data.data() + dst, cell.data.data() + size_t(row) * row_bytes, row_bytes);
      }
    }
    return true;
  }
  return false;
}

}  // namespace d3::glyphs
