from __future__ import annotations

import mmap
import struct


def iter_bar_entries(mm: mmap.mmap) -> tuple[str, list[tuple[str, int, int, int]]]:
    if mm[:4] != b"ESPN":
        raise ValueError("not an ESPN .bar archive")
    (version,) = struct.unpack_from("<I", mm, 4)
    pos = 12 + 264 + 8
    if version > 3:
        _unk3, table_offset = struct.unpack_from("<Iq", mm, pos)
    else:
        (table_offset,) = struct.unpack_from("<i", mm, pos)
    pos = table_offset
    (root_len,) = struct.unpack_from("<I", mm, pos)
    pos += 4
    root_name = mm[pos : pos + root_len * 2].decode("utf-16-le")
    pos += root_len * 2
    (num_files,) = struct.unpack_from("<I", mm, pos)
    pos += 4
    entries: list[tuple[str, int, int, int]] = []
    for _ in range(num_files):
        if version > 3:
            (offset,) = struct.unpack_from("<q", mm, pos)
            pos += 8
        else:
            (offset,) = struct.unpack_from("<i", mm, pos)
            pos += 4
        _size1, size2 = struct.unpack_from("<ii", mm, pos)
        pos += 8
        if version >= 5:
            pos += 4
        if version < 6:
            pos += 8
        (name_len,) = struct.unpack_from("<I", mm, pos)
        pos += 4
        name = mm[pos : pos + name_len * 2].decode("utf-16-le")
        pos += name_len * 2
        compressed = 0
        if version > 3:
            (compressed,) = struct.unpack_from("<I", mm, pos)
            pos += 4
        entries.append((name, offset, size2, compressed))
    return root_name, entries


def read_entries(mm: mmap.mmap) -> list[tuple[str, int, int, int]]:
    return iter_bar_entries(mm)[1]
