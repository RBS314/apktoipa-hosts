"""Independently re-check an .ipa/.tipa: page hashes, special slots, bounds. Usage: verify_sig.py app.tipa"""
import hashlib
import plistlib
import struct
import sys
import zipfile

z = zipfile.ZipFile(sys.argv[1])
root = next(n for n in z.namelist() if n.count("/") == 2 and n.endswith("Info.plist")).rsplit("/", 1)[0]
info = z.read(root + "/Info.plist")
exe = root + "/" + plistlib.loads(info)["CFBundleExecutable"]
assert z.getinfo(exe).external_attr >> 16 & 0o111, "main binary isn't executable"
b, seal = z.read(exe), z.read(root + "/_CodeSignature/CodeResources")
off, link = 32, None
for _ in range(struct.unpack_from("<I", b, 16)[0]):
    cmd, size = struct.unpack_from("<II", b, off)
    if cmd == 0x19 and b[off + 8:off + 18] == b"__LINKEDIT":
        link = struct.unpack_from("<QQ", b, off + 40)
    if cmd == 0x1D:
        start, length = struct.unpack_from("<II", b, off + 8)
    off += size
assert start + length == len(b) == sum(link), "signature isn't at the end of __LINKEDIT"
magic, total, count = struct.unpack_from(">III", b, start)
assert magic == 0xFADE0CC0 and total <= length
blobs = {}
for i in range(count):
    slot, o = struct.unpack_from(">II", b, start + 12 + 8 * i)
    blobs[slot] = b[start + o:start + o + struct.unpack_from(">I", b, start + o + 4)[0]]
for slot in (0, 0x1000):
    cd = blobs[slot]
    _, _, ver, flags, ho, io, ns, nc, limit, hs, ht = struct.unpack_from(">9IBB", cd)
    h = lambda d: hashlib.new({1: "sha1", 2: "sha256"}[ht], d).digest()
    assert limit == start
    for p in range(nc):
        assert cd[ho + p * hs:ho + p * hs + hs] == h(b[p * 4096:min(limit, p * 4096 + 4096)]), f"page {p}"
    for n, d in ((1, info), (2, blobs[2]), (3, seal), (5, blobs[5]), (7, blobs[7])):
        assert cd[ho - n * hs:ho - n * hs + hs] == h(d), f"special slot {n}"
print("signature OK:", cd[io:cd.index(b"\0", io)].decode(), f"{nc} pages")
