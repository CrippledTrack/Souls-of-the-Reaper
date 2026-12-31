"""Read-only access to Diablo III's console archives (CPKs/*.cpk, version 7).

Supports both big-endian (Xbox 360) and little-endian (PS4) archives.
Only listing names and reading files is implemented; nothing is written.
"""
import os
import struct
import zlib

MAGIC = 0xA1B2C3D4


def _unpack(data, pos, count, width):
    """Unpack `count` unsigned fields of `width` bits (MSB first) from data[pos:]."""
    out = []
    bit = pos * 8
    mask = (1 << width) - 1
    span = (width + 7) // 8 + 1
    for _ in range(count):
        byte = bit >> 3
        chunk = int.from_bytes(data[byte:byte + span].ljust(span, b"\0"), "big")
        out.append((chunk >> (span * 8 - (bit & 7) - width)) & mask)
        bit += width
    return out, (bit + 7) >> 3


def _decrypt(data):
    """Decrypt a chunk whose stored size has bit 15 set (64-bit ciphertext-fed XOR stream)."""
    key = 0x873AE8E53C11D761
    out = bytearray(len(data))
    for i, byte in enumerate(data):
        out[i] = byte ^ (key & 0xFF)
        key = (key >> 8) | (byte << 56)
    return bytes(out)


class Archive:
    def __init__(self, path):
        self.path = path
        self.file = open(path, "rb")
        head = self.file.read(72)
        if len(head) < 72:
            self.file.close()
            raise ValueError(f"{path}: truncated archive header")
        if struct.unpack_from(">I", head, 0)[0] == MAGIC:
            self.endian = ">"
        elif struct.unpack_from("<I", head, 0)[0] == MAGIC:
            self.endian = "<"
        else:
            self.file.close()
            raise ValueError(f"{path}: not a Diablo III CPK archive")
        (magic, version, decomp_size, layout, files, locations, header_sector, size_bits, count_bits,
         index_bits, location_bits, cs2do_bits, ds2cs_bits, _crc, read_sector, self.sector_size,
         _reserved) = struct.unpack(f"{self.endian}IIQ14I", head)
        if magic != MAGIC or version != 7:
            self.file.close()
            raise ValueError(f"{path}: unsupported CPK version {version}")
        self.first = header_sector if layout == 10 else header_sector * read_sector
        self.file.seek(0)
        data = self.file.read(self.first)
        entry_bits = 64 + size_bits + count_bits + index_bits
        raw, pos = _unpack(data, 72, files, entry_bits)
        self.entries = []
        for value in raw:
            index = value & ((1 << index_bits) - 1)
            value >>= index_bits + count_bits
            size = value & ((1 << size_bits) - 1)
            self.entries.append((value >> size_bits, size, index))
        self.locations, pos = _unpack(data, pos, locations, location_bits)
        sectors = (os.path.getsize(path) - self.first) // self.sector_size
        self.cs2do, pos = _unpack(data, pos, sectors, cs2do_bits)
        self.ds2cs, pos = _unpack(data, pos, (decomp_size + self.sector_size - 1) // self.sector_size,
                                  ds2cs_bits)
        offsets = struct.unpack_from(f"{self.endian}{files}I", data, pos)
        pos += 4 * files
        self.names = {}
        for i, offset in enumerate(offsets):
            end = data.index(b"\0", pos + offset)
            self.names[data[pos + offset:end].decode("latin-1")] = i
        self._sector_cache = {}
        self._sector_order = []

    def close(self):
        self.file.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _sector(self, index):
        cached = self._sector_cache.get(index)
        if cached is not None:
            return cached
        self.file.seek(self.first + index * self.sector_size)
        blob = self.file.read(self.sector_size)
        out = bytearray()
        pos = 0
        while pos + 6 <= len(blob):
            low, high, stored = struct.unpack_from(f"{self.endian}3H", blob, pos)
            if stored == 0:
                break
            size = low | (high << 16)
            data = blob[pos + 6:pos + 6 + (stored & 0x7FFF)]
            if stored & 0x8000:
                data = _decrypt(data)
            chunk = zlib.decompressobj().decompress(data)
            out += chunk.ljust(size, b"\0")[:size] if size else chunk
            pos += 6 + (stored & 0x7FFF)
        result = bytes(out)
        self._sector_cache[index] = result
        self._sector_order.append(index)
        if len(self._sector_order) > 8:
            del self._sector_cache[self._sector_order.pop(0)]
        return result

    def read(self, name, max_bytes=None):
        _, size, index = self.entries[self.names[name]]
        if max_bytes is not None and max_bytes < size:
            size = max_bytes
        offset = self.locations[index]
        sector = self.ds2cs[offset // self.sector_size]
        while sector > 0 and self.cs2do[sector] > offset:
            sector -= 1
        start = self.cs2do[sector]
        buf = bytearray()
        while start + len(buf) < offset + size:
            buf += self._sector(sector)
            sector += 1
            if sector < len(self.cs2do):
                buf = buf[:self.cs2do[sector] - start]
        return bytes(buf[offset - start:offset - start + size])
