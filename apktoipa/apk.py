"""Open .apk / .apks / .apkm / .xapk files, including split APK sets."""
import io
import re
import zipfile

from . import ConvertError
from .axml import Color, Element, Ref, Resources, parse_axml


class Apk:
    name_override = None

    def __init__(self, path):
        self.path = path
        self._keep, self.index = [], {}
        try:
            outer = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise ConvertError(f"Can't open this file as an APK: {e}") from e
        names = outer.namelist()
        if "AndroidManifest.xml" in names:
            zips = [outer]
        else:
            inner = [n for n in names if n.lower().endswith(".apk")]
            if not inner:
                if "BundleConfig.pb" in names:
                    raise ConvertError("This is an .aab bundle. Build an APK from it first (bundletool).")
                raise ConvertError("This file has no AndroidManifest.xml, so it isn't an APK.")
            zips = []
            for n in inner:
                try:
                    zips.append(zipfile.ZipFile(io.BytesIO(outer.read(n))))
                except zipfile.BadZipFile:
                    raise ConvertError(f"The split {n} is damaged (or encrypted, as some .apkm files are).")
            # The base APK is the one whose manifest has no "split" attribute.
            zips.sort(key=lambda z: self._is_split(z))
        self.res = Resources()
        for z in zips:
            self._keep.append(z)
            for info in z.infolist():
                if not info.is_dir():
                    self.index.setdefault(info.filename, (z, info))
            if "resources.arsc" in z.namelist():
                try:
                    self.res.add(z.read("resources.arsc"))
                except Exception:   # a hardened table only costs us the name and icon
                    pass
        try:
            self.manifest = parse_axml(self.read("AndroidManifest.xml"))
        except Exception as e:
            raise ConvertError(f"The Android manifest can't be read: {e}") from e

    @staticmethod
    def _is_split(z):
        try:
            return "split" in parse_axml(z.read("AndroidManifest.xml")).attrs
        except Exception:
            return True

    # -- files -----------------------------------------------------------
    def names(self, prefix=""):
        return [n for n in self.index if n.startswith(prefix)]

    def has(self, name):
        return name in self.index

    def read(self, name):
        z, info = self.index[name]
        try:
            return z.read(info)
        except RuntimeError as e:
            raise ConvertError(f"{name} is encrypted inside the APK.") from e

    def size(self, name):
        return self.index[name][1].file_size

    def xml(self, name):
        return parse_axml(self.read(name)) if self.has(name) else None

    def dex_strings(self, pattern):
        out = set()
        for n in self.index:
            if re.fullmatch(r"classes\d*\.dex", n):
                out.update(m.group(0) for m in re.finditer(pattern, self.read(n)))
        return out

    # -- manifest --------------------------------------------------------
    @property
    def package(self):
        return str(self.manifest.get("package", "app.unknown"))

    @property
    def application(self):
        return next(self.manifest.iter("application"), None) or Element("application", {})

    @property
    def label(self):
        if self.name_override:
            return self.name_override
        for src in (self.application, self.main_activity):
            if src is not None and src.get("label") is not None:
                v = self.res.first(src.get("label"))
                if isinstance(v, str) and v.strip():
                    return v.strip()
        return self.package.rsplit(".", 1)[-1]

    @property
    def version(self):
        v = self.res.first(self.manifest.get("versionName", "1.0"))
        m = re.match(r"\d+(\.\d+){0,2}", str(v or ""))
        return m.group(0) if m else "1.0"

    @property
    def version_code(self):
        return str(self.manifest.get("versionCode", 1))

    @property
    def permissions(self):
        return sorted({str(e.get("name", "")).rsplit(".", 1)[-1]
                       for e in self.manifest.iter("uses-permission")})

    @property
    def main_activity(self):
        for tag in ("activity", "activity-alias"):
            for act in self.manifest.iter(tag):
                if any(c.get("name") == "android.intent.category.LAUNCHER" for c in act.iter("category")):
                    target = act.get("targetActivity")
                    if tag == "activity-alias" and target:
                        for real in self.manifest.iter("activity"):
                            if real.get("name") == target:
                                return real
                    return act
        return None

    def meta(self):
        out = {}
        for m in self.manifest.iter("meta-data"):
            v = m.get("value", m.get("resource"))
            out[str(m.get("name"))] = self.res.first(v) if isinstance(v, Ref) else v
        return out

    @property
    def orientation(self):
        """'portrait', 'landscape' or 'any'."""
        act = self.main_activity
        v = act.get("screenOrientation") if act else None
        if v in (0, 6, 8, 11):
            return "landscape"
        if v in (1, 7, 9, 12):
            return "portrait"
        return "any"

    # -- icon ------------------------------------------------------------
    def icon_candidates(self):
        """Bitmaps as ('bitmap', bytes) or ('adaptive', background, foreground), best first."""
        bitmaps, adaptive = [], []
        for key in ("icon", "roundIcon"):
            for owner in (self.application, self.main_activity):
                ref = owner.get(key) if owner is not None else None
                if ref is None:
                    continue
                for v in self.res.all(ref):
                    if not isinstance(v, str) or not self.has(v):
                        continue
                    if v.lower().endswith((".png", ".webp", ".jpg")):
                        bitmaps.append(("bitmap", self.read(v)))
                    elif v.endswith(".xml"):
                        got = self._adaptive(v)
                        if got:
                            adaptive.append(got)
        return adaptive + bitmaps

    def _adaptive(self, name):
        try:
            root = self.xml(name)
        except Exception:
            return None
        if root.tag != "adaptive-icon":
            return None
        layers = {}
        for tag in ("background", "foreground"):
            el = next(root.iter(tag), None)
            if el is None:
                return None
            for v in self.res.all(el.get("drawable")):
                if isinstance(v, (Color, int)) and not isinstance(v, (Ref, bool)):
                    layers[tag] = int(v)
                    break
                if isinstance(v, str) and self.has(v) and v.lower().endswith((".png", ".webp")):
                    layers[tag] = self.read(v)
                    break
        if not isinstance(layers.get("foreground"), bytes):
            return None     # vector artwork
        return ("adaptive", layers.get("background", 0xFFFFFFFF), layers["foreground"])
