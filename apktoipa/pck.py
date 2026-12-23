"""Write Godot .pck archives from the loose files in an Android export."""
import hashlib
import struct


def build(files, engine):
    """files: {relative path: bytes}. engine: (major, minor, patch). Returns pck bytes."""
    major, minor, patch = engine
    v2 = major >= 4
    names = sorted(files)
    entries = []
    for n in names:
        raw = ("res://" + n).encode()
        raw += b"\0" * (-len(raw) % 4)
        entries.append(raw)
    head = 4 + 16 + (12 if v2 else 0) + 64 + 4
    directory = sum(4 + len(e) + 8 + 8 + 16 + (4 if v2 else 0) for e in entries)
    pos = base = (head + directory + 31) // 32 * 32
    out = bytearray(struct.pack("<4s4I", b"GDPC", 2 if v2 else 1, major, minor, patch))
    if v2:
        out += struct.pack("<IQ", 0, 0)     # flags, file base (offsets are absolute)
    out += bytes(64) + struct.pack("<I", len(names))
    for n, raw in zip(names, entries):
        data = files[n]
        out += struct.pack("<I", len(raw)) + raw + struct.pack("<QQ", pos, len(data))
        out += hashlib.md5(data).digest() + (bytes(4) if v2 else b"")
        pos += (len(data) + 31) // 32 * 32
    out += bytes(base - len(out))
    for n in names:
        out += files[n] + bytes(-len(files[n]) % 32)
    return bytes(out)


def read(b):
    """Parse a v1/v2 pck back into {path: bytes} (used by tests)."""
    magic, ver, *_ = struct.unpack_from("<4s4I", b)
    assert magic == b"GDPC"
    p, fbase = 20, 0
    if ver == 2:
        _, fbase = struct.unpack_from("<IQ", b, p)
        p += 12
    p += 64
    n, = struct.unpack_from("<I", b, p)
    p += 4
    out = {}
    for _ in range(n):
        ln, = struct.unpack_from("<I", b, p)
        name = b[p + 4:p + 4 + ln].rstrip(b"\0").decode()
        p += 4 + ln
        off, size = struct.unpack_from("<QQ", b, p)
        md5 = b[p + 16:p + 32]
        p += 32 + (4 if ver == 2 else 0)
        data = b[fbase + off:fbase + off + size]
        assert hashlib.md5(data).digest() == md5, name
        out[name.removeprefix("res://")] = data
    return out
