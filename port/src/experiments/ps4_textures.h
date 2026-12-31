#pragma once
// Shadow-only PS4 higher-resolution texture streaming from base PS4 CPKs.
//
// Configured via the SOTR_PS4_TEXTURES environment variable:
//   <path-to-ps4_textures.idx>|<path-to-ps4-CPKs-dir>
//
// On first upload of a 2D BC-compressed texture in Shadow, if its Xbox 360 mip0
// CRC32 + dimensions + block size match an entry in the S4TX index, this reads
// the corresponding higher-res .tex directly out of the PS4 CPK v7 archive,
// detiles its 8x8 Morton (GNM 1D-thin) mip chain, and replaces the TextureUpload
// payload in place. Zero external libraries (self-contained RFC 1950/1951 inflate).

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
#include <string>
#include <unordered_set>
#include <utility>
#include <vector>

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#include <dlfcn.h>
#endif

namespace d3::ps4tex {
namespace detail {

inline uint32_t ReadU16LE(const uint8_t *p) {
  return uint32_t(p[0]) | (uint32_t(p[1]) << 8);
}

inline uint32_t ReadU32LE(const uint8_t *p) {
  return uint32_t(p[0]) | (uint32_t(p[1]) << 8) | (uint32_t(p[2]) << 16) |
         (uint32_t(p[3]) << 24);
}

inline uint64_t ReadU64LE(const uint8_t *p) {
  return uint64_t(ReadU32LE(p)) | (uint64_t(ReadU32LE(p + 4)) << 32);
}

inline uint32_t Crc32(const uint8_t *data, size_t len) {
  static uint32_t t[4][256];
  static bool ready = false;
  if (!ready) {
    for (uint32_t i = 0; i < 256; ++i) {
      uint32_t c = i;
      for (int k = 0; k < 8; ++k)
        c = (c & 1) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
      t[0][i] = c;
    }
    for (uint32_t i = 0; i < 256; ++i) {
      t[1][i] = (t[0][i] >> 8) ^ t[0][t[0][i] & 0xFFu];
      t[2][i] = (t[1][i] >> 8) ^ t[0][t[1][i] & 0xFFu];
      t[3][i] = (t[2][i] >> 8) ^ t[0][t[2][i] & 0xFFu];
    }
    ready = true;
  }
  uint32_t c = 0xFFFFFFFFu;
  size_t i = 0;
  for (; i + 4 <= len; i += 4) {
    c ^= ReadU32LE(data + i);
    c = t[3][c & 0xFFu] ^ t[2][(c >> 8) & 0xFFu] ^ t[1][(c >> 16) & 0xFFu] ^ t[0][c >> 24];
  }
  for (; i < len; ++i)
    c = t[0][(c ^ data[i]) & 0xFFu] ^ (c >> 8);
  return c ^ 0xFFFFFFFFu;
}

// --- Optional native libz (dlopen) for 20x faster CPK sector decompression ---

struct ZStream {
  const uint8_t *next_in;
  unsigned int avail_in;
  unsigned long total_in;
  uint8_t *next_out;
  unsigned int avail_out;
  unsigned long total_out;
  const char *msg;
  void *state;
  void *(*zalloc)(void *, unsigned int, unsigned int);
  void (*zfree)(void *, void *);
  void *opaque;
  int data_type;
  unsigned long adler;
  unsigned long reserved;
};

struct SystemZlib {
  int (*inflate_init)(ZStream *, const char *, int) = nullptr;
  int (*inflate)(ZStream *, int) = nullptr;
  int (*inflate_end)(ZStream *) = nullptr;
  bool ready = false;
};

inline const SystemZlib &GetSystemZlib() {
  static SystemZlib api = []() {
    SystemZlib out;
#if defined(_WIN32)
    static constexpr const char *kNames[] = {"zlib1.dll", "zlib.dll"};
    HMODULE lib = nullptr;
    for (const char *name : kNames) {
      lib = LoadLibraryA(name);
      if (lib)
        break;
    }
    auto load = [&](const char *sym) -> void * {
      return lib ? reinterpret_cast<void *>(GetProcAddress(lib, sym)) : nullptr;
    };
#elif defined(__APPLE__)
    void *lib = dlopen("libz.1.dylib", RTLD_LAZY | RTLD_LOCAL);
    auto load = [&](const char *sym) -> void * { return lib ? dlsym(lib, sym) : nullptr; };
#else
    static constexpr const char *kNames[] = {"libz.so.1", "libz.so"};
    void *lib = nullptr;
    for (const char *name : kNames) {
      lib = dlopen(name, RTLD_LAZY | RTLD_LOCAL);
      if (lib)
        break;
    }
    auto load = [&](const char *sym) -> void * { return lib ? dlsym(lib, sym) : nullptr; };
#endif
    if (!lib)
      return out;
    out.inflate_init = reinterpret_cast<decltype(out.inflate_init)>(load("inflateInit_"));
    out.inflate = reinterpret_cast<decltype(out.inflate)>(load("inflate"));
    out.inflate_end = reinterpret_cast<decltype(out.inflate_end)>(load("inflateEnd"));
    out.ready = out.inflate_init && out.inflate && out.inflate_end;
    return out;
  }();
  return api;
}

inline bool InflateSystemZlib(const uint8_t *src, size_t src_len, std::vector<uint8_t> &out,
                              size_t expected_out) {
  const auto &z = GetSystemZlib();
  if (!z.ready)
    return false;
  ZStream strm{};
  strm.next_in = src;
  strm.avail_in = static_cast<unsigned int>(src_len);
  if (z.inflate_init(&strm, "1.2.11", int(sizeof(ZStream))) != 0)
    return false;
  const size_t start_size = out.size();
  size_t cap = expected_out > 0 ? expected_out : std::max<size_t>(src_len * 4, 4096);
  out.resize(start_size + cap);
  int ret = 0;
  for (;;) {
    strm.next_out = out.data() + start_size + strm.total_out;
    strm.avail_out = static_cast<unsigned int>(out.size() - start_size - strm.total_out);
    ret = z.inflate(&strm, 2 /* Z_SYNC_FLUSH */);
    if (ret == 1 /* Z_STREAM_END */)
      break;
    if (expected_out > 0 && strm.total_out >= expected_out)
      break;
    if (ret == 0 /* Z_OK */ && strm.avail_out == 0) {
      out.resize(out.size() + std::max<size_t>(cap, 16384));
      continue;
    }
    if (ret == -5 /* Z_BUF_ERROR */ && strm.avail_in == 0 && strm.total_out > 0)
      break;
    if (ret != 0) {
      z.inflate_end(&strm);
      out.resize(start_size);
      return false;
    }
    if (strm.avail_in == 0)
      break;
  }
  out.resize(start_size + strm.total_out);
  z.inflate_end(&strm);
  return true;
}

// --- Self-contained RFC 1950 (zlib) + RFC 1951 (DEFLATE) fallback inflate ---

struct BitReader {
  const uint8_t *data = nullptr;
  size_t size = 0;
  size_t pos = 0;
  uint32_t bitbuf = 0;
  int bitcnt = 0;

  bool Ensure(int n) {
    while (bitcnt < n) {
      if (pos >= size)
        return false;
      bitbuf |= uint32_t(data[pos++]) << bitcnt;
      bitcnt += 8;
    }
    return true;
  }

  bool ReadBits(int n, uint32_t &out) {
    if (n == 0) {
      out = 0;
      return true;
    }
    if (!Ensure(n))
      return false;
    out = bitbuf & ((1u << n) - 1u);
    bitbuf >>= n;
    bitcnt -= n;
    return true;
  }

  void AlignByte() {
    const int drop = bitcnt & 7;
    bitbuf >>= drop;
    bitcnt -= drop;
  }

  bool ReadAlignedBytes(uint8_t *dst, size_t n) {
    AlignByte();
    size_t i = 0;
    while (i < n && bitcnt >= 8) {
      dst[i++] = uint8_t(bitbuf & 0xFFu);
      bitbuf >>= 8;
      bitcnt -= 8;
    }
    if (pos + (n - i) > size)
      return false;
    if (n > i) {
      std::memcpy(dst + i, data + pos, n - i);
      pos += (n - i);
    }
    return true;
  }
};

struct HuffTable {
  static constexpr int kMaxBits = 15;
  uint16_t count[kMaxBits + 1]{};
  uint16_t symbol[288]{};

  bool Build(const uint8_t *lengths, int num_syms) {
    std::memset(count, 0, sizeof(count));
    for (int i = 0; i < num_syms; ++i) {
      if (lengths[i] > kMaxBits)
        return false;
      count[lengths[i]]++;
    }
    if (count[0] == num_syms)
      return true;
    int left = 1;
    for (int len = 1; len <= kMaxBits; ++len) {
      left <<= 1;
      left -= count[len];
      if (left < 0)
        return false;
    }
    uint16_t offs[kMaxBits + 1]{};
    for (int len = 1; len < kMaxBits; ++len)
      offs[len + 1] = uint16_t(offs[len] + count[len]);
    for (int sym = 0; sym < num_syms; ++sym) {
      if (lengths[sym] != 0)
        symbol[offs[lengths[sym]]++] = uint16_t(sym);
    }
    return true;
  }

  bool Decode(BitReader &br, uint32_t &out) const {
    int code = 0;
    int first = 0;
    int index = 0;
    for (int len = 1; len <= kMaxBits; ++len) {
      uint32_t bit = 0;
      if (!br.ReadBits(1, bit))
        return false;
      code |= int(bit);
      const int c = count[len];
      if (code - c < first) {
        out = symbol[index + (code - first)];
        return true;
      }
      index += c;
      first = (first + c) << 1;
      code <<= 1;
    }
    return false;
  }
};

inline bool InflateCodes(BitReader &br, const HuffTable &litlen, const HuffTable &dist,
                         std::vector<uint8_t> &out, size_t expected_out) {
  static constexpr uint16_t kLenBase[29] = {
      3,  4,  5,  6,  7,  8,  9,  10, 11,  13,  15,  17,  19,  23, 27,
      31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258};
  static constexpr uint8_t kLenExtra[29] = {
      0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2,
      2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0};
  static constexpr uint16_t kDistBase[30] = {
      1,    2,    3,    4,    5,    7,    9,    13,    17,    25,
      33,   49,   65,   97,   129,  193,  257,  385,   513,   769,
      1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577};
  static constexpr uint8_t kDistExtra[30] = {
      0, 0, 0,  0,  1,  1,  2,  2,  3,  3,  4,  4,  5,  5,  6,
      6, 7, 7,  8,  8,  9,  9, 10, 10, 11, 11, 12, 12, 13, 13};

  for (;;) {
    if (expected_out > 0 && out.size() >= expected_out)
      return true;
    uint32_t sym = 0;
    if (!litlen.Decode(br, sym))
      return expected_out > 0 && out.size() >= expected_out;
    if (sym < 256) {
      out.push_back(uint8_t(sym));
    } else if (sym == 256) {
      return true;
    } else {
      sym -= 257;
      if (sym >= 29)
        return false;
      uint32_t extra = 0;
      if (!br.ReadBits(kLenExtra[sym], extra))
        return expected_out > 0 && out.size() >= expected_out;
      const uint32_t length = kLenBase[sym] + extra;
      uint32_t dsym = 0;
      if (!dist.Decode(br, dsym) || dsym >= 30)
        return false;
      if (!br.ReadBits(kDistExtra[dsym], extra))
        return expected_out > 0 && out.size() >= expected_out;
      const uint32_t distance = kDistBase[dsym] + extra;
      if (distance == 0 || distance > out.size())
        return false;
      size_t src = out.size() - distance;
      out.reserve(out.size() + length);
      for (uint32_t i = 0; i < length; ++i)
        out.push_back(out[src + i]);
    }
  }
}

inline bool InflateZlib(const uint8_t *src, size_t src_len, std::vector<uint8_t> &out,
                        size_t expected_out = 0) {
  if (src_len < 2)
    return false;
  const uint8_t cmf = src[0];
  const uint8_t flg = src[1];
  if ((cmf & 0x0Fu) != 8u)
    return false;
  if (((uint32_t(cmf) << 8) | flg) % 31u != 0)
    return false;
  if (flg & 0x20u)  // preset dictionary not used by CPK
    return false;

  BitReader br{src + 2, src_len - 2, 0, 0, 0};
  uint32_t bfinal = 0;
  do {
    if (expected_out > 0 && out.size() >= expected_out)
      return true;
    uint32_t btype = 0;
    if (!br.ReadBits(1, bfinal) || !br.ReadBits(2, btype))
      return expected_out > 0 && out.size() >= expected_out;
    if (btype == 0) {
      uint8_t hdr[4];
      if (!br.ReadAlignedBytes(hdr, 4))
        return expected_out > 0 && out.size() >= expected_out;
      const uint16_t len = uint16_t(ReadU16LE(hdr));
      const uint16_t nlen = uint16_t(ReadU16LE(hdr + 2));
      if (uint16_t(len ^ 0xFFFFu) != nlen)
        return false;
      const size_t at = out.size();
      out.resize(at + len);
      if (!br.ReadAlignedBytes(out.data() + at, len))
        return false;
    } else if (btype == 1) {
      uint8_t ll[288], dl[32];
      for (int i = 0; i < 144; ++i) ll[i] = 8;
      for (int i = 144; i < 256; ++i) ll[i] = 9;
      for (int i = 256; i < 280; ++i) ll[i] = 7;
      for (int i = 280; i < 288; ++i) ll[i] = 8;
      for (int i = 0; i < 32; ++i) dl[i] = 5;
      HuffTable litlen, dist;
      if (!litlen.Build(ll, 288) || !dist.Build(dl, 32))
        return false;
      if (!InflateCodes(br, litlen, dist, out, expected_out))
        return false;
    } else if (btype == 2) {
      static constexpr uint8_t kOrder[19] = {
          16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15};
      uint32_t hlit = 0, hdist = 0, hclen = 0;
      if (!br.ReadBits(5, hlit) || !br.ReadBits(5, hdist) || !br.ReadBits(4, hclen))
        return expected_out > 0 && out.size() >= expected_out;
      hlit += 257;
      hdist += 1;
      hclen += 4;
      if (hlit > 286 || hdist > 30)
        return false;
      uint8_t cl[19]{};
      for (uint32_t i = 0; i < hclen; ++i) {
        uint32_t v = 0;
        if (!br.ReadBits(3, v))
          return false;
        cl[kOrder[i]] = uint8_t(v);
      }
      HuffTable code_tbl;
      if (!code_tbl.Build(cl, 19))
        return false;
      uint8_t lengths[316]{};
      uint32_t idx = 0;
      const uint32_t total = hlit + hdist;
      while (idx < total) {
        uint32_t sym = 0;
        if (!code_tbl.Decode(br, sym))
          return false;
        if (sym < 16) {
          lengths[idx++] = uint8_t(sym);
        } else {
          uint32_t rep = 0;
          uint8_t val = 0;
          if (sym == 16) {
            if (idx == 0 || !br.ReadBits(2, rep))
              return false;
            val = lengths[idx - 1];
            rep += 3;
          } else if (sym == 17) {
            if (!br.ReadBits(3, rep))
              return false;
            rep += 3;
          } else if (sym == 18) {
            if (!br.ReadBits(7, rep))
              return false;
            rep += 11;
          } else {
            return false;
          }
          if (idx + rep > total)
            return false;
          for (uint32_t r = 0; r < rep; ++r)
            lengths[idx++] = val;
        }
      }
      HuffTable litlen, dist;
      if (!litlen.Build(lengths, int(hlit)) || !dist.Build(lengths + hlit, int(hdist)))
        return false;
      if (!InflateCodes(br, litlen, dist, out, expected_out))
        return false;
    } else {
      return false;
    }
  } while (!bfinal);
  return true;
}

// --- Read-only Diablo III CPK v7 (little-endian PS4) archive ---

inline bool Seek64(std::FILE *f, uint64_t offset) {
#if defined(_WIN32)
  return _fseeki64(f, static_cast<__int64>(offset), SEEK_SET) == 0;
#else
  return fseeko(f, static_cast<off_t>(offset), SEEK_SET) == 0;
#endif
}

inline uint64_t FileSize64(std::FILE *f) {
#if defined(_WIN32)
  _fseeki64(f, 0, SEEK_END);
  const auto sz = _ftelli64(f);
  _fseeki64(f, 0, SEEK_SET);
  return sz > 0 ? uint64_t(sz) : 0;
#else
  fseeko(f, 0, SEEK_END);
  const auto sz = ftello(f);
  fseeko(f, 0, SEEK_SET);
  return sz > 0 ? uint64_t(sz) : 0;
#endif
}

// Unpack `count` unsigned fields of `width` bits (MSB-first, up to 64 bits; for entry_bits > 64
// we unpack directly in CpkArchive::Open).
inline size_t UnpackU64(const uint8_t *data, size_t data_len, size_t pos, uint32_t count,
                        uint32_t width, std::vector<uint64_t> &out) {
  out.resize(count);
  uint64_t bit = uint64_t(pos) * 8;
  for (uint32_t i = 0; i < count; ++i) {
    uint64_t val = 0;
    uint32_t rem = width;
    while (rem > 0) {
      const size_t byte_idx = size_t(bit >> 3);
      const uint32_t bit_off = uint32_t(bit & 7);
      const uint32_t take = std::min(rem, 8u - bit_off);
      const uint8_t b = byte_idx < data_len ? data[byte_idx] : 0;
      const uint32_t shift = 8u - bit_off - take;
      val = (val << take) | ((b >> shift) & ((1u << take) - 1u));
      bit += take;
      rem -= take;
    }
    out[i] = val;
  }
  return size_t((bit + 7) >> 3);
}

inline void DecryptChunk(uint8_t *data, size_t len) {
  uint64_t key = 0x873AE8E53C11D761ull;
  for (size_t i = 0; i < len; ++i) {
    const uint8_t b = data[i];
    data[i] = uint8_t(b ^ (key & 0xFFu));
    key = (key >> 8) | (uint64_t(b) << 56);
  }
}

class CpkArchive {
 public:
  struct Entry {
    uint32_t size = 0;
    uint32_t loc_index = 0;
  };

  ~CpkArchive() {
    if (file_)
      std::fclose(file_);
  }

  bool Open(const std::filesystem::path &path) {
    file_ = std::fopen(path.string().c_str(), "rb");
    if (!file_)
      return false;
    const uint64_t file_size = FileSize64(file_);
    uint8_t head[72];
    if (file_size < 72 || std::fread(head, 1, 72, file_) != 72)
      return false;
    if (ReadU32LE(head) != 0xA1B2C3D4u)  // PS4 CPKs are little-endian
      return false;
    const uint32_t version = ReadU32LE(head + 4);
    if (version != 7)
      return false;
    const uint64_t decomp_size = ReadU64LE(head + 8);
    const uint32_t layout = ReadU32LE(head + 16);
    const uint32_t files = ReadU32LE(head + 20);
    const uint32_t locations = ReadU32LE(head + 24);
    const uint32_t header_sector = ReadU32LE(head + 28);
    const uint32_t size_bits = ReadU32LE(head + 32);
    const uint32_t count_bits = ReadU32LE(head + 36);
    const uint32_t index_bits = ReadU32LE(head + 40);
    const uint32_t location_bits = ReadU32LE(head + 44);
    const uint32_t cs2do_bits = ReadU32LE(head + 48);
    const uint32_t ds2cs_bits = ReadU32LE(head + 52);
    const uint32_t read_sector = ReadU32LE(head + 60);
    sector_size_ = ReadU32LE(head + 64);
    if (sector_size_ == 0 || sector_size_ > (16u << 20))
      return false;
    first_ = (layout == 10) ? uint64_t(header_sector)
                            : uint64_t(header_sector) * uint64_t(read_sector);
    if (first_ < 72 || first_ > file_size)
      return false;

    std::vector<uint8_t> hdr(static_cast<size_t>(first_));
    if (!Seek64(file_, 0) || std::fread(hdr.data(), 1, hdr.size(), file_) != hdr.size())
      return false;

    // Unpack entries: each entry is 64-bit hash + size_bits + count_bits + index_bits.
    // Skip the 64-bit hash and only keep (size, loc_index).
    entries_.resize(files);
    uint64_t bit = 72ull * 8ull;
    auto read_bits = [&](uint32_t width) -> uint64_t {
      uint64_t val = 0;
      uint32_t rem = width;
      while (rem > 0) {
        const size_t byte_idx = size_t(bit >> 3);
        const uint32_t bit_off = uint32_t(bit & 7);
        const uint32_t take = std::min(rem, 8u - bit_off);
        const uint8_t b = byte_idx < hdr.size() ? hdr[byte_idx] : 0;
        const uint32_t shift = 8u - bit_off - take;
        val = (val << take) | ((b >> shift) & ((1u << take) - 1u));
        bit += take;
        rem -= take;
      }
      return val;
    };
    for (uint32_t i = 0; i < files; ++i) {
      bit += 64;  // skip 64-bit hash
      entries_[i].size = uint32_t(read_bits(size_bits));
      bit += count_bits;  // skip count
      entries_[i].loc_index = uint32_t(read_bits(index_bits));
    }
    size_t pos = size_t((bit + 7) >> 3);
    pos = UnpackU64(hdr.data(), hdr.size(), pos, locations, location_bits, locations_);
    const uint32_t sectors = uint32_t((file_size - first_) / sector_size_);
    pos = UnpackU64(hdr.data(), hdr.size(), pos, sectors, cs2do_bits, cs2do_);
    const uint32_t ds_count = uint32_t((decomp_size + sector_size_ - 1) / sector_size_);
    UnpackU64(hdr.data(), hdr.size(), pos, ds_count, ds2cs_bits, ds2cs_);
    return !cs2do_.empty() && !ds2cs_.empty();
  }

  bool ReadEntry(uint32_t entry_index, std::vector<uint8_t> &out) {
    if (entry_index >= entries_.size())
      return false;
    const Entry &e = entries_[entry_index];
    if (e.loc_index >= locations_.size() || e.size == 0)
      return false;
    const uint64_t offset = locations_[e.loc_index];
    const size_t ds_idx = size_t(offset / sector_size_);
    if (ds_idx >= ds2cs_.size())
      return false;
    size_t sector = size_t(ds2cs_[ds_idx]);
    if (sector >= cs2do_.size())
      sector = cs2do_.size() - 1;
    while (sector > 0 && cs2do_[sector] > offset)
      --sector;
    const uint64_t start = cs2do_[sector];
    std::vector<uint8_t> buf;
    buf.reserve(e.size + sector_size_);
    while (start + buf.size() < offset + e.size) {
      if (sector >= cs2do_.size())
        return false;
      const std::vector<uint8_t> *sec = ReadSector(sector);
      if (!sec)
        return false;
      buf.insert(buf.end(), sec->begin(), sec->end());
      ++sector;
      if (sector < cs2do_.size() && start + buf.size() > cs2do_[sector])
        buf.resize(size_t(cs2do_[sector] - start));
    }
    const size_t rel = size_t(offset - start);
    if (rel + e.size > buf.size())
      return false;
    out.assign(buf.begin() + rel, buf.begin() + rel + e.size);
    return true;
  }

 private:
  struct CachedSector {
    size_t index = SIZE_MAX;
    uint64_t stamp = 0;
    std::vector<uint8_t> data;
  };

  const std::vector<uint8_t> *ReadSector(size_t index) {
    ++lru_clock_;
    CachedSector *victim = &cache_[0];
    for (auto &c : cache_) {
      if (c.index == index) {
        c.stamp = lru_clock_;
        return &c.data;
      }
      if (c.stamp < victim->stamp)
        victim = &c;
    }
    CachedSector &slot = *victim;
    slot.index = SIZE_MAX;
    slot.stamp = lru_clock_;
    slot.data.clear();

    sector_blob_.resize(sector_size_);
    if (!Seek64(file_, first_ + uint64_t(index) * sector_size_))
      return nullptr;
    const size_t got = std::fread(sector_blob_.data(), 1, sector_size_, file_);
    if (got < 6)
      return nullptr;

    const bool use_sys_zlib = GetSystemZlib().ready;
    size_t pos = 0;
    while (pos + 6 <= got) {
      const uint32_t low = ReadU16LE(sector_blob_.data() + pos);
      const uint32_t high = ReadU16LE(sector_blob_.data() + pos + 2);
      const uint32_t stored = ReadU16LE(sector_blob_.data() + pos + 4);
      if (stored == 0)
        break;
      const uint32_t expected = low | (high << 16);
      const uint32_t comp_len = stored & 0x7FFFu;
      if (pos + 6 + comp_len > got)
        return nullptr;
      uint8_t *chunk_ptr = sector_blob_.data() + pos + 6;
      if (stored & 0x8000u)
        DecryptChunk(chunk_ptr, comp_len);
      chunk_tmp_.clear();
      const bool ok = use_sys_zlib ? InflateSystemZlib(chunk_ptr, comp_len, chunk_tmp_, expected)
                                   : InflateZlib(chunk_ptr, comp_len, chunk_tmp_, expected);
      if (!ok)
        return nullptr;
      if (expected > 0) {
        if (chunk_tmp_.size() < expected)
          chunk_tmp_.resize(expected, 0);
        else if (chunk_tmp_.size() > expected)
          chunk_tmp_.resize(expected);
      }
      slot.data.insert(slot.data.end(), chunk_tmp_.begin(), chunk_tmp_.end());
      pos += 6 + comp_len;
    }
    slot.index = index;
    return &slot.data;
  }

  std::FILE *file_ = nullptr;
  uint64_t first_ = 0;
  uint32_t sector_size_ = 0;
  std::vector<Entry> entries_;
  std::vector<uint64_t> locations_;
  std::vector<uint64_t> cs2do_;
  std::vector<uint64_t> ds2cs_;
  std::array<CachedSector, 64> cache_{};
  uint64_t lru_clock_ = 0;
  std::vector<uint8_t> sector_blob_;
  std::vector<uint8_t> chunk_tmp_;
};

// --- PS4 GNM 1D-thin (8x8 Morton) detiler ---

inline uint32_t Morton8x8(uint32_t lx, uint32_t ly) {
  return (lx & 1u) | ((ly & 1u) << 1) | ((lx & 2u) << 1) | ((ly & 2u) << 2) |
         ((lx & 4u) << 2) | ((ly & 4u) << 3);
}

inline bool DetilePs4Mips(const uint8_t *src, size_t src_len, uint32_t width, uint32_t height,
                          uint32_t bpb, uint32_t mips, std::vector<uint32_t> &level_offsets,
                          std::vector<uint8_t> &out) {
  // First verify source length covers all requested mips and compute total output size.
  size_t total_src = 0;
  size_t total_dst = 0;
  for (uint32_t level = 0; level < mips; ++level) {
    const uint32_t lw = std::max(width >> level, 1u);
    const uint32_t lh = std::max(height >> level, 1u);
    const uint32_t bw = (lw + 3u) / 4u;
    const uint32_t bh = (lh + 3u) / 4u;
    const uint32_t pbw = (bw + 7u) & ~7u;
    const uint32_t pbh = (bh + 7u) & ~7u;
    total_src += size_t(pbw) * pbh * bpb;
    total_dst += size_t(bw) * bh * bpb;
  }
  if (total_src > src_len)
    return false;

  out.resize(total_dst);
  level_offsets.clear();
  level_offsets.reserve(mips);

  size_t src_at = 0;
  size_t dst_at = 0;
  for (uint32_t level = 0; level < mips; ++level) {
    const uint32_t lw = std::max(width >> level, 1u);
    const uint32_t lh = std::max(height >> level, 1u);
    const uint32_t bw = (lw + 3u) / 4u;
    const uint32_t bh = (lh + 3u) / 4u;
    const uint32_t pbw = (bw + 7u) & ~7u;
    const uint32_t pbh = (bh + 7u) & ~7u;
    const uint32_t tiles_w = pbw >> 3;

    level_offsets.push_back(uint32_t(dst_at));
    const uint8_t *mip_src = src + src_at;
    uint8_t *mip_dst = out.data() + dst_at;
    for (uint32_t by = 0; by < bh; ++by) {
      const uint32_t ty = by >> 3;
      const uint32_t ly = by & 7u;
      for (uint32_t bx = 0; bx < bw; ++bx) {
        const size_t tile_idx = size_t(ty) * tiles_w + (bx >> 3);
        const size_t elem_idx = tile_idx * 64 + Morton8x8(bx & 7u, ly);
        std::memcpy(mip_dst + (size_t(by) * bw + bx) * bpb, mip_src + elem_idx * bpb, bpb);
      }
    }
    src_at += size_t(pbw) * pbh * bpb;
    dst_at += size_t(bw) * bh * bpb;
  }
  return true;
}

// --- S4TX Index + Lazy Archive Manager ---

struct IndexEntry {
  uint32_t x360_crc32 = 0;
  uint16_t x360_w = 0;
  uint16_t x360_h = 0;
  uint16_t ps4_w = 0;
  uint16_t ps4_h = 0;
  uint8_t bpb = 0;
  uint8_t ps4_mips = 0;
  uint8_t ps4_bc_override = 0;  // 0=keep X360 format, 1=BC1, 2=BC2, 3=BC3
  uint16_t cpk_index = 0;
  uint32_t ps4_entry_index = 0;
  uint32_t ps4_mip0_offset = 0;
};

class Store {
 public:
  static Store &Instance() {
    static Store store;
    return store;
  }

  bool Load(const std::filesystem::path &index_path, const std::filesystem::path &ps4_cpk_dir) {
    std::lock_guard<std::mutex> lock(mu_);
    cpk_dir_ = ps4_cpk_dir;
    cpk_names_.clear();
    archives_.clear();
    entries_.clear();
    dims_.clear();

    std::ifstream in(index_path, std::ios::binary);
    if (!in)
      return false;
    std::vector<uint8_t> raw((std::istreambuf_iterator<char>(in)),
                             std::istreambuf_iterator<char>());
    if (raw.size() < 16 || std::memcmp(raw.data(), "S4TX", 4) != 0)
      return false;
    const uint32_t version = ReadU32LE(raw.data() + 4);
    const uint32_t cpk_count = ReadU32LE(raw.data() + 8);
    const uint32_t entry_count = ReadU32LE(raw.data() + 12);
    if (version != 1)
      return false;

    size_t pos = 16;
    cpk_names_.reserve(cpk_count);
    for (uint32_t i = 0; i < cpk_count; ++i) {
      if (pos + 2 > raw.size())
        return false;
      const uint32_t len = ReadU16LE(raw.data() + pos);
      pos += 2;
      if (pos + len > raw.size())
        return false;
      cpk_names_.emplace_back(reinterpret_cast<const char *>(raw.data() + pos), len);
      pos += len;
    }
    if (pos + size_t(entry_count) * 24 > raw.size())
      return false;

    entries_.resize(entry_count);
    for (uint32_t i = 0; i < entry_count; ++i) {
      const uint8_t *p = raw.data() + pos + size_t(i) * 24;
      IndexEntry &e = entries_[i];
      e.x360_crc32 = ReadU32LE(p + 0);
      e.x360_w = uint16_t(ReadU16LE(p + 4));
      e.x360_h = uint16_t(ReadU16LE(p + 6));
      e.ps4_w = uint16_t(ReadU16LE(p + 8));
      e.ps4_h = uint16_t(ReadU16LE(p + 10));
      e.bpb = p[12];
      e.ps4_mips = uint8_t(p[13] & 0x0Fu);
      e.ps4_bc_override = uint8_t((p[13] >> 4) & 0x0Fu);
      e.cpk_index = uint16_t(ReadU16LE(p + 14));
      e.ps4_entry_index = ReadU32LE(p + 16);
      e.ps4_mip0_offset = ReadU32LE(p + 20);
      dims_.insert((uint32_t(e.x360_w) << 16) | e.x360_h);
    }
    archives_.resize(cpk_count);
    return !entries_.empty();
  }

  void InitFromEnvOnce() {
    std::call_once(init_flag_, [this]() {
      const char *env = std::getenv("SOTR_PS4_TEXTURES");
      if (!env || !*env)
        return;
      std::string spec(env);
      const size_t sep = spec.find('|');
      if (sep == std::string::npos || sep == 0 || sep + 1 >= spec.size())
        return;
      Load(spec.substr(0, sep), spec.substr(sep + 1));
    });
  }

  bool Swap(uint32_t x360_w, uint32_t x360_h, uint32_t bpb, const uint8_t *guest_base,
            size_t guest_base_bytes, uint32_t &out_w, uint32_t &out_h, uint32_t &out_levels,
            uint8_t &out_bc_override, std::vector<uint32_t> &out_level_offsets,
            std::vector<uint8_t> &out_data) {
    if (entries_.empty() || !guest_base || guest_base_bytes == 0)
      return false;
    if (dims_.find((x360_w << 16) | x360_h) == dims_.end())
      return false;

    const uint32_t crc = Crc32(guest_base, guest_base_bytes);
    auto it = std::lower_bound(entries_.begin(), entries_.end(), crc,
                               [](const IndexEntry &e, uint32_t c) { return e.x360_crc32 < c; });
    const IndexEntry *hit = nullptr;
    for (; it != entries_.end() && it->x360_crc32 == crc; ++it) {
      if (it->x360_w == x360_w && it->x360_h == x360_h && it->bpb == bpb) {
        hit = &*it;
        break;
      }
    }
    if (!hit || hit->cpk_index >= cpk_names_.size())
      return false;

    std::vector<uint8_t> tex_file;
    {
      std::lock_guard<std::mutex> lock(mu_);
      auto &arch = archives_[hit->cpk_index];
      if (!arch) {
        auto opened = std::make_unique<CpkArchive>();
        if (!opened->Open(cpk_dir_ / cpk_names_[hit->cpk_index]))
          return false;
        arch = std::move(opened);
      }
      if (!arch->ReadEntry(hit->ps4_entry_index, tex_file))
        return false;
    }
    if (hit->ps4_mip0_offset >= tex_file.size())
      return false;

    const uint32_t ps4_bpb =
        (hit->ps4_bc_override == 1) ? 8u
        : (hit->ps4_bc_override == 2 || hit->ps4_bc_override == 3) ? 16u
        : hit->bpb;
    std::vector<uint32_t> new_offsets;
    std::vector<uint8_t> new_data;
    if (!DetilePs4Mips(tex_file.data() + hit->ps4_mip0_offset,
                       tex_file.size() - hit->ps4_mip0_offset, hit->ps4_w, hit->ps4_h, ps4_bpb,
                       hit->ps4_mips, new_offsets, new_data))
      return false;

    out_w = hit->ps4_w;
    out_h = hit->ps4_h;
    out_levels = hit->ps4_mips;
    out_bc_override = hit->ps4_bc_override;
    out_level_offsets = std::move(new_offsets);
    out_data = std::move(new_data);
    return true;
  }

  size_t EntryCount() const { return entries_.size(); }

 private:
  std::once_flag init_flag_;
  std::mutex mu_;
  std::filesystem::path cpk_dir_;
  std::vector<std::string> cpk_names_;
  std::vector<std::unique_ptr<CpkArchive>> archives_;
  std::vector<IndexEntry> entries_;
  std::unordered_set<uint32_t> dims_;
};

}  // namespace detail

inline size_t EntryCount() {
  auto &store = detail::Store::Instance();
  store.InitFromEnvOnce();
  return store.EntryCount();
}

inline bool SwapTexture(uint32_t x360_w, uint32_t x360_h, uint32_t bpb, const uint8_t *guest_base,
                        size_t guest_base_bytes, uint32_t &out_w, uint32_t &out_h,
                        uint32_t &out_levels, uint8_t &out_bc_override,
                        std::vector<uint32_t> &out_level_offsets, std::vector<uint8_t> &out_data) {
  auto &store = detail::Store::Instance();
  store.InitFromEnvOnce();
  return store.Swap(x360_w, x360_h, bpb, guest_base, guest_base_bytes, out_w, out_h, out_levels,
                    out_bc_override, out_level_offsets, out_data);
}

}  // namespace d3::ps4tex
