"""Offline checks: python -m unittest discover tests"""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from apktoipa import ConvertError, ble, build, codesign, detect, icons, pck  # noqa: E402


class Units(unittest.TestCase):
    def test_pck_round_trip(self):
        files = {"project.binary": b"ECFG" + bytes(50), "a/é.txt": b"", ".godot/x.ctex": b"z" * 33}
        for engine in ((3, 6, 2), (4, 5, 1)):
            self.assertEqual(pck.read(pck.build(files, engine)), files)

    def test_godot_version(self):
        self.assertEqual(detect.godot_version(b"\0" + b"4.3.stable.official\0"), ("4.3", "stable", False))
        self.assertEqual(detect.godot_version(b"\x003.5.2.stable.mono.official\0"), ("3.5.2", "stable", True))
        self.assertEqual(detect.godot_version(b"nothing 1.2.3"), (None, None, False))

    def test_bundle_id(self):
        self.assertEqual(build.bundle_id("com.my_app.x"), "com.my-app.x.apk2ipa")

    def test_path_traversal_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            for bad in ("../x", "a/../../x", "/etc/x"):
                with self.assertRaises(ConvertError):
                    build._safe_join(d, bad)
            self.assertTrue(build._safe_join(d, "a/b.js"))

    def test_der(self):
        self.assertEqual(codesign._der({"a": True}).hex(), "b00830060c01610101ff")
        self.assertEqual(codesign._der(128).hex(), "02020080")

    def test_icons_survive_bad_input(self):
        out = icons.render([("bitmap", b"junk")], "Ünï")
        self.assertEqual(struct.unpack(">2I", out["Icon60@3x.png"][16:24]), (180, 180))

    @staticmethod
    def snoop(cmds):
        out = b"btsnoop\0" + struct.pack(">II", 1, 1002)
        for t, op, p in cmds:
            rec = b"\x01" + struct.pack("<HB", op, len(p)) + p
            out += struct.pack(">4Iq", len(rec), len(rec), 2, 0, int(t * 1e6)) + rec
        return out

    def test_ble_log(self):
        a, b = bytes.fromhex("020106 05ffffff0102"), bytes.fromhex("020106 05ffffff0304")
        ext = lambda d: bytes([1, 3, 1, len(d)]) + d
        on, off = bytes([1, 1, 1, 0, 0, 0]), bytes([0, 1, 1])
        cmds = []
        for i, d in enumerate((a, a, b, b)):
            cmds += [(i * 3, 0x2037, ext(d)), (i * 3 + .01, 0x2039, on), (i * 3 + .5, 0x2039, off)]
        items, presses, notes = ble.buttons(self.snoop(cmds))
        self.assertEqual((presses, [x["frames"] for x in items], notes), (4, [[a.hex()], [b.hex()]], []))
        # Legacy commands, split fragments and the old Android vendor command
        pad = bytes(31 - len(a))
        for cmds in ([(0, 0x2008, bytes([len(a)]) + a + pad), (0.1, 0x200A, b"\1")],
                     [(0, 0x2037, bytes([1, 1, 1, 4]) + a[:4]), (0.1, 0x2037, bytes([1, 2, 1, len(a) - 4]) + a[4:]), (0.2, 0x2039, on)],
                     [(0, 0xFD54, bytes([2, len(a)]) + a + pad + b"\1"), (0.1, 0xFD54, bytes([5, 1, 1]))]):
            self.assertEqual([p for _, p in ble.adverts(self.snoop(cmds))], [a])

    def test_ble_changing_code_is_flagged(self):
        cmds = [(0, 0x200A, b"\1")]
        for i in range(5):
            d = bytes([4, 0xFF, 0xFF, 0xFF, i])
            cmds.append((i * 2 + 1, 0x2008, bytes([len(d)]) + d + bytes(26)))
        self.assertTrue(any("counter" in n for n in ble.buttons(self.snoop(cmds))[2]))

    def test_ble_popup_records_are_ignored(self):
        d = bytes.fromhex("06ff4c00070100")
        self.assertEqual(ble.buttons(self.snoop([(0, 0x2008, bytes([len(d)]) + d + bytes(24)), (1, 0x200A, b"\1")]))[0], [])


if __name__ == "__main__":
    unittest.main()
