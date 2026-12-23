"""Offline checks: python -m unittest discover tests"""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from apktoipa import ConvertError, build, codesign, detect, icons, pck  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
