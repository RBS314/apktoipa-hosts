"""Ad-hoc ("fake") signing for iOS app bundles, equivalent to `ldid -S`.

TrollStore and AppSync both accept ad-hoc signatures. Signing here, after the bundle is
final, keeps the identifier, Info.plist hash and resource seal consistent.
"""
import hashlib
import plistlib
import struct
from pathlib import Path

LC_CODE_SIGNATURE, LC_SEGMENT_64 = 0x1D, 0x19
PAGE = 4096


def _der_len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag, body):
    return bytes([tag]) + _der_len(len(body)) + body


def _der(v):
    if isinstance(v, bool):
        return _tlv(0x01, b"\xff" if v else b"\0")
    if isinstance(v, int):
        return _tlv(0x02, v.to_bytes(v.bit_length() // 8 + 1, "big", signed=True))
    if isinstance(v, str):
        return _tlv(0x0C, v.encode())
    if isinstance(v, (list, tuple)):
        return _tlv(0x30, b"".join(_der(x) for x in v))
    if isinstance(v, dict):
        return _tlv(0xB0, b"".join(_tlv(0x30, _der(k) + _der(v[k])) for k in sorted(v)))
    raise TypeError(type(v))


def _blob(magic, body):
    return struct.pack(">II", magic, len(body) + 8) + body


def _code_directory(code, ident, special, algo, exec_limit, is_main):
    name, htype = ("sha1", 1) if algo == "sha1" else ("sha256", 2)
    size = 20 if htype == 1 else 32
    digest = lambda b: hashlib.new(name, b).digest()
    slots = [digest(special[i]) if special.get(i) else bytes(size) for i in range(7, 0, -1)]
    pages = [digest(code[i:i + PAGE]) for i in range(0, len(code), PAGE)]
    header = 88
    ident_off = header
    hash_off = ident_off + len(ident) + 1 + len(slots) * size
    body = struct.pack(">IIIIIII", 0x20400, 0x2, hash_off, ident_off, len(slots), len(pages), len(code))
    body += struct.pack(">BBBBI", size, htype, 0, 12, 0)          # hash info, page size 2^12
    body += struct.pack(">IIIQ", 0, 0, 0, 0)                      # scatter, team, spare, codeLimit64
    body += struct.pack(">QQQ", 0, exec_limit, 1 if is_main else 0)
    assert len(body) + 8 == header
    return _blob(0xFADE0C02, body + ident + b"\0" + b"".join(slots) + b"".join(pages))


def sign_macho(path, ident, entitlements=None, info=None, resources=None):
    b = bytearray(Path(path).read_bytes())
    if b[:4] != b"\xcf\xfa\xed\xfe":
        raise ValueError(f"{path} is not a thin 64-bit Mach-O")
    filetype, ncmds, sizeofcmds = struct.unpack_from("<3I", b, 12)
    off, linkedit, sigcmd, text_size, first_section = 32, None, None, 0, len(b)
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", b, off)
        if cmd == LC_SEGMENT_64:
            seg = bytes(b[off + 8:off + 24]).rstrip(b"\0")
            if seg == b"__LINKEDIT":
                linkedit = off
            elif seg == b"__TEXT":
                text_size = struct.unpack_from("<Q", b, off + 48)[0]
                for s in range(struct.unpack_from("<I", b, off + 64)[0]):
                    so = struct.unpack_from("<I", b, off + 72 + 80 * s + 48)[0]
                    if so:
                        first_section = min(first_section, so)
        elif cmd == LC_CODE_SIGNATURE:
            sigcmd = off
        off += size
    if sigcmd is not None:
        start = struct.unpack_from("<I", b, sigcmd + 8)[0]
        del b[start:]
    else:
        if off + 16 > first_section:
            raise ValueError(f"no room for a signature command in {path}")
        b += bytes(-len(b) % 16)
        start, sigcmd = len(b), off
        struct.pack_into("<II", b, 16, ncmds + 1, sizeofcmds + 16)
        struct.pack_into("<II", b, off, LC_CODE_SIGNATURE, 16)

    ident = ident.encode()
    blobs = {2: _blob(0xFADE0C01, struct.pack(">I", 0))}     # empty requirements
    if entitlements is not None:
        blobs[5] = _blob(0xFADE7171, plistlib.dumps(entitlements))
        der = _tlv(0x70, _der(1) + _der(entitlements))
        blobs[7] = _blob(0xFADE7172, der)
    special = {1: info, 2: blobs[2], 3: resources, 5: blobs.get(5), 7: blobs.get(7)}

    pages = (start + PAGE - 1) // PAGE
    fixed = 12 + 8 * 6 + sum(map(len, blobs.values())) + 8
    total = fixed + 2 * (88 + len(ident) + 1) + (7 + pages) * 52
    total = (total + 0x3FFF) // 0x1000 * 0x1000
    # The load commands are covered by the page hashes, so set them before hashing.
    struct.pack_into("<II", b, sigcmd + 8, start, total)
    foff = struct.unpack_from("<Q", b, linkedit + 40)[0]
    filesize = start + total - foff
    struct.pack_into("<Q", b, linkedit + 48, filesize)
    struct.pack_into("<Q", b, linkedit + 32, (filesize + 0x3FFF) // 0x4000 * 0x4000)

    code, main = bytes(b[:start]), filetype == 2
    parts = [(0, _code_directory(code, ident, special, "sha1", text_size, main))]
    parts += sorted(blobs.items())
    parts += [(0x1000, _code_directory(code, ident, special, "sha256", text_size, main)),
              (0x10000, _blob(0xFADE0B01, b""))]
    pos, index, payload = 12 + 8 * len(parts), b"", b""
    for slot, blob in parts:
        index += struct.pack(">II", slot, pos + len(payload))
        payload += blob
    body = struct.pack(">I", len(parts)) + index + payload
    sig = _blob(0xFADE0CC0, body)
    assert len(sig) <= total
    Path(path).write_bytes(bytes(b) + sig + bytes(total - len(sig)))


def _is_macho(p):
    with open(p, "rb") as f:
        return f.read(4) == b"\xcf\xfa\xed\xfe"


def sign_app(app, entitlements):
    """Sign nested code, seal resources, then sign the main executable."""
    app = Path(app)
    info = (app / "Info.plist").read_bytes()
    meta = plistlib.loads(info)
    main = app / meta["CFBundleExecutable"]
    for p in sorted(app.rglob("*"), key=lambda p: -len(p.parts)):
        if p == main or not p.is_file() or not _is_macho(p):
            continue
        fw = p.parent
        if fw.suffix == ".framework" and (fw / "Info.plist").exists():
            fi = (fw / "Info.plist").read_bytes()
            sign_macho(p, plistlib.loads(fi).get("CFBundleIdentifier", p.name), None, fi, _seal(fw, p))
        else:
            sign_macho(p, p.stem)
    sign_macho(main, meta["CFBundleIdentifier"], entitlements, info, _seal(app, main))


def _seal(bundle, main):
    files, files2 = {}, {}
    nested = [p for p in bundle.rglob("*.framework") if p.is_dir()]
    for p in sorted(bundle.rglob("*")):
        rel = p.relative_to(bundle).as_posix()
        if not p.is_file() or p == main or rel.startswith("_CodeSignature/"):
            continue
        if any(n in p.parents for n in nested):
            continue
        # Info.plist and PkgInfo are sealed through the CodeDirectory's special slots,
        # not the resource directory; codesign --strict rejects the seal if they appear here.
        if rel in ("Info.plist", "PkgInfo"):
            continue
        data = p.read_bytes()
        files[rel] = hashlib.sha1(data).digest()
        files2[rel] = {"hash2": hashlib.sha256(data).digest()}
    for n in nested:
        exe = n / plistlib.loads((n / "Info.plist").read_bytes())["CFBundleExecutable"]
        files2[n.relative_to(bundle).as_posix()] = {
            "cdhash": cdhash(exe), "requirement": f'cdhash H"{cdhash(exe).hex()}"'}
    plist = plistlib.dumps({
        "files": files, "files2": files2,
        "rules": {"^.*": True, "^.*\\.lproj/": {"optional": True, "weight": 1000.0},
                  "^version.plist$": True},
        "rules2": {"^.*": True, "^(Frameworks|PlugIns)/": {"nested": True, "weight": 10.0},
                   ".*\\.dSYM($|/)": {"weight": 11.0}, "^Info\\.plist$": {"omit": True, "weight": 20.0},
                   "^PkgInfo$": {"omit": True, "weight": 20.0}}})
    out = bundle / "_CodeSignature"
    out.mkdir(exist_ok=True)
    (out / "CodeResources").write_bytes(plist)
    return plist


def cdhash(path):
    """SHA-256 CodeDirectory hash, truncated, as codesign prints it."""
    b = Path(path).read_bytes()
    off = 32
    for _ in range(struct.unpack_from("<I", b, 16)[0]):
        cmd, size = struct.unpack_from("<II", b, off)
        if cmd == LC_CODE_SIGNATURE:
            s = struct.unpack_from("<I", b, off + 8)[0]
            for i in range(struct.unpack_from(">I", b, s + 8)[0]):
                slot, o = struct.unpack_from(">II", b, s + 12 + 8 * i)
                if slot == 0x1000:
                    n = struct.unpack_from(">I", b, s + o + 4)[0]
                    return hashlib.sha256(b[s + o:s + o + n]).digest()[:20]
        off += size
    raise ValueError(f"{path} has no signature")
