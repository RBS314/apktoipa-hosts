"""Readers for Android binary XML and resources.arsc (standard library only)."""
import struct

TYPE_REF, TYPE_STRING = 0x01, 0x03
NO_ENTRY = 0xFFFFFFFF

# Attribute names can be stripped by resource shrinkers; the ids always survive.
ATTR_IDS = {
    0x01010001: "label", 0x01010002: "icon", 0x01010003: "name", 0x01010024: "value",
    0x01010025: "resource", 0x0101001E: "screenOrientation", 0x0101021B: "versionCode",
    0x0101021C: "versionName", 0x0101020C: "minSdkVersion", 0x01010199: "drawable",
    0x0101052C: "roundIcon", 0x01010026: "mimeType", 0x01010027: "scheme", 0x01010028: "host",
    0x01010202: "targetActivity",
}


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def string_pool(b, off):
    count, _styles, flags, start = struct.unpack_from("<4I", b, off + 8)
    header = u16(b, off + 2)
    utf8 = bool(flags & 0x100)
    out = []
    for i in range(count):
        p = off + start + u32(b, off + header + 4 * i)
        try:
            if utf8:
                p += 2 if b[p] & 0x80 else 1
                n = b[p]
                p += 1
                if n & 0x80:
                    n = ((n & 0x7F) << 8) | b[p]
                    p += 1
                out.append(b[p:p + n].decode("utf-8", "replace"))
            else:
                n = u16(b, p)
                p += 2
                if n & 0x8000:
                    n = ((n & 0x7FFF) << 16) | u16(b, p)
                    p += 2
                out.append(b[p:p + 2 * n].decode("utf-16-le", "replace"))
        except (IndexError, struct.error):
            out.append("")
    return out


class Ref(int):
    """A resource id."""


class Color(int):
    """An ARGB colour."""


def typed(vtype, data, strings):
    if vtype == TYPE_STRING:
        return strings[data] if data < len(strings) else ""
    if vtype == TYPE_REF:
        return Ref(data)
    if vtype == 0x12:
        return data != 0
    if vtype == 0x04:
        return struct.unpack("<f", struct.pack("<I", data))[0]
    if 0x1C <= vtype <= 0x1F:
        return Color(data)
    return data


class Element:
    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.children, self.text = tag, attrs, [], ""

    def get(self, name, default=None):
        return self.attrs.get(name, default)

    def iter(self, tag=None):
        if tag is None or self.tag == tag:
            yield self
        for c in self.children:
            yield from c.iter(tag)


def parse_axml(b):
    """Return the root Element of a binary XML file."""
    if len(b) < 8 or u16(b, 0) != 0x0003:
        raise ValueError("not binary XML")
    strings, resmap = [], []
    root, stack = None, []
    off = u16(b, 2)
    while off + 8 <= len(b):
        kind, header, size = struct.unpack_from("<HHI", b, off)
        if size < 8:
            break
        if kind == 0x0001:
            strings = string_pool(b, off)
        elif kind == 0x0180:
            resmap = [u32(b, o) for o in range(off + header, off + size, 4)]
        elif kind == 0x0102:
            ext = off + header
            name = u32(b, ext + 4)
            a_start, a_size, a_count = struct.unpack_from("<3H", b, ext + 8)
            attrs = {}
            for i in range(a_count):
                p = ext + a_start + i * a_size
                an, raw = u32(b, p + 4), u32(b, p + 8)
                vtype, data = b[p + 15], u32(b, p + 16)
                key = ATTR_IDS.get(resmap[an]) if an < len(resmap) else None
                key = key or (strings[an] if an < len(strings) else "?")
                value = typed(vtype, data, strings)
                if raw != NO_ENTRY and vtype == TYPE_STRING:
                    value = strings[raw]
                attrs[key] = value
            el = Element(strings[name], attrs)
            if stack:
                stack[-1].children.append(el)
            else:
                root = root or el
            stack.append(el)
        elif kind == 0x0103:
            if stack:
                stack.pop()
        off += size
    if root is None:
        raise ValueError("empty binary XML")
    return root


class Resources:
    """Resource id -> every configured value, best density first."""

    def __init__(self, b=b""):
        self.values = {}
        self.names = {}
        if b:
            self.add(b)

    def add(self, b):
        if u16(b, 0) != 0x0002:
            return
        off, strings = u16(b, 2), []
        while off + 8 <= len(b):
            kind, header, size = struct.unpack_from("<HHI", b, off)
            if size < 8:
                break
            if kind == 0x0001:
                strings = string_pool(b, off)
            elif kind == 0x0200:
                self._package(b, off, header, size, strings)
            off += size

    def _package(self, b, base, header, size, strings):
        pkg = u32(b, base + 8)
        types = string_pool(b, base + u32(b, base + 268))
        keys = string_pool(b, base + u32(b, base + 276))
        off = base + header
        while off + 8 <= base + size:
            kind, hdr, csize = struct.unpack_from("<HHI", b, off)
            if csize < 8:
                break
            if kind == 0x0201:
                self._type(b, off, hdr, pkg, types, keys, strings)
            off += csize

    def _type(self, b, off, hdr, pkg, types, keys, strings):
        tid, flags = b[off + 8], b[off + 9]
        count, start = u32(b, off + 12), u32(b, off + 16)
        cfg = off + 20
        lang = bytes(b[cfg + 8:cfg + 10])
        density = u16(b, cfg + 14)
        night = len(b) > cfg + 29 and u32(b, cfg) > 29 and (b[cfg + 29] & 0x30) == 0x20
        for i in range(count):
            if flags & 1:      # sparse
                idx, rel = struct.unpack_from("<HH", b, off + hdr + 4 * i)
                rel *= 4
            elif flags & 2:    # 16-bit offsets
                rel, idx = u16(b, off + hdr + 2 * i), i
                if rel == 0xFFFF:
                    continue
                rel *= 4
            else:
                rel, idx = u32(b, off + hdr + 4 * i), i
                if rel == NO_ENTRY:
                    continue
            e = off + start + rel
            eflags = u16(b, e + 2)
            if eflags & 1:     # complex (styles, arrays): not needed here
                continue
            if eflags & 8:     # compact entry
                key, vtype, data = u16(b, e), eflags >> 8, u32(b, e + 4)
            else:
                key = u32(b, e + 4)
                v = e + u16(b, e)
                vtype, data = b[v + 3], u32(b, v + 4)
            rid = (pkg << 24) | (tid << 16) | idx
            self.values.setdefault(rid, []).append(
                (lang, night, density, typed(vtype, data, strings)))
            if key < len(keys) and 0 < tid <= len(types):
                self.names[rid] = f"{types[tid - 1]}/{keys[key]}"

    def all(self, value, depth=0):
        """Every concrete value behind `value`, default locale and highest density first."""
        if not isinstance(value, Ref):
            return [value]
        if depth > 8:
            return []

        def rank(v):
            lang, night, density, _ = v
            plain = lang == b"\0\0"
            # anydpi (0xFFFE) holds adaptive-icon XML; keep it first, callers filter it.
            return (not plain, lang != b"en", night, -density)

        out = []
        for v in sorted(self.values.get(int(value), []), key=rank):
            out += self.all(v[3], depth + 1)
        return out

    def first(self, value, default=None):
        found = self.all(value)
        return found[0] if found else default

    def by_name(self, name):
        for rid, n in self.names.items():
            if n == name:
                return Ref(rid)
        return None
