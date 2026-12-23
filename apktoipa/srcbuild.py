"""Build a .tipa/.ipa straight from a folder of source, with no APK.

Supported folders are the ones whose content iOS can actually run: a web app
(plain HTML/JS, Cordova or Capacitor). Detection and packaging happen on the PC;
only the compiled WebKit host comes from GitHub, exactly as for a converted APK.
"""
import json
import plistlib
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from . import ConvertError, codesign, hosts, icons
from .build import ORIENT, _host_path, _safe_join, _zip, host_is_simulator, safe_filename
from .detect import Plan

# Folders that are never part of a web app's shipped files.
SKIP_DIRS = {"node_modules", ".git", ".github", ".idea", ".vscode", "platforms",
             "plugins", ".gradle", "android", "ios", "__pycache__", ".dart_tool"}
# Where a built web app usually lives, best first.
WEB_DIRS = ("www", "dist", "build", "public", "out", "web", "app", "docs", ".")
ICON_GLOBS = ("icon.png", "icon-512.png", "icon-1024.png", "logo.png", "appicon.png",
              "resources/icon.png", "resources/ios/icon/*.png", "assets/icon*.png",
              "assets/icons/*.png", "src/assets/icon*.png", "public/icon*.png",
              "public/logo*.png", "public/favicon*.png", "favicon.png", "www/img/logo*.png")


def _json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def _ts_value(text, key):
    m = re.search(key + r"""\s*:\s*['"]([^'"]+)['"]""", text)
    return m.group(1) if m else None


def _slug(name):
    s = re.sub(r"[^A-Za-z0-9]+", "", name) or "app"
    return s[0].lower() + s[1:] if s else "app"


def _bundle_id(package):
    parts = [re.sub(r"[^A-Za-z0-9-]", "-", p) for p in str(package).split(".") if p]
    if len(parts) < 2:
        parts = ["com", "apktoipa"] + parts
    return ".".join(parts) + ".apk2ipa"


def _find_dir(folder, rel):
    if not rel:
        return None
    d = (folder / rel).resolve()
    try:
        d.relative_to(folder.resolve())
    except ValueError:
        return None
    return d if d.is_dir() else None


def _web_root(folder, prefer=()):
    """The directory that holds index.html, trying the usual build outputs first."""
    for rel in list(prefer) + list(WEB_DIRS):
        d = _find_dir(folder, rel)
        if d and (d / "index.html").is_file():
            return d
    # Last resort: the shallowest index.html that isn't inside a skipped folder.
    best = None
    for p in folder.rglob("index.html"):
        if any(part in SKIP_DIRS for part in p.relative_to(folder).parts):
            continue
        depth = len(p.relative_to(folder).parts)
        if best is None or depth < best[0]:
            best = (depth, p.parent)
    return best[1] if best else None


def _cordova(folder):
    cfg = folder / "config.xml"
    if not cfg.is_file():
        return None
    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(cfg.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ET.ParseError):
        return None
    if "cordova" not in (root.tag + cfg.read_text("utf-8", "replace")[:400]).lower() \
            and not root.tag.endswith("widget"):
        return None
    ns = {"w": root.tag.split("}")[0].strip("{")} if "}" in root.tag else {}

    def find(tag):
        return root.find("w:" + tag, ns) if ns else root.find(tag)
    start, fullscreen, orientation = "index.html", False, "any"
    content = find("content")
    if content is not None and content.get("src"):
        start = content.get("src")
    for pref in (root.findall("w:preference", ns) if ns else root.findall("preference")):
        k, v = (pref.get("name") or "").lower(), (pref.get("value") or "").lower()
        if k == "fullscreen":
            fullscreen = v == "true"
        elif k == "orientation" and v in ("portrait", "landscape"):
            orientation = v
    web = _web_root(folder, prefer=("www",))
    if not web:
        return None
    name_el = find("name")
    label = (name_el.text.strip() if name_el is not None and name_el.text else None) or folder.name
    return Plan("cordova", "Cordova app (source)", "HTML/JavaScript Cordova project.",
                data={"rootdir": web, "start": start, "fullscreen": fullscreen, "orientation": orientation,
                      "allow": [], "label": label, "package": root.get("id") or _slug(label),
                      "version": root.get("version") or "1.0"})


def _capacitor(folder):
    cfg_json = folder / "capacitor.config.json"
    app_id = app_name = web_dir = None
    if cfg_json.is_file():
        c = _json(cfg_json)
        app_id, app_name, web_dir = c.get("appId"), c.get("appName"), c.get("webDir")
    else:
        ts = next((folder / n for n in ("capacitor.config.ts", "capacitor.config.js") if (folder / n).is_file()), None)
        if ts:
            t = ts.read_text(encoding="utf-8", errors="replace")
            app_id, app_name, web_dir = _ts_value(t, "appId"), _ts_value(t, "appName"), _ts_value(t, "webDir")
        else:
            pkg = _json(folder / "package.json")
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
            if not any(k.startswith("@capacitor/") for k in deps):
                return None
    web = _web_root(folder, prefer=(web_dir,) if web_dir else ("www", "dist", "build", "public"))
    if not web:
        return None
    label = app_name or _json(folder / "package.json").get("name") or folder.name
    return Plan("capacitor", "Capacitor / Ionic app (source)", "HTML/JavaScript Capacitor project.",
                data={"rootdir": web, "start": "index.html", "fullscreen": False, "orientation": "any",
                      "allow": [], "label": label, "package": app_id or _slug(label),
                      "version": _json(folder / "package.json").get("version") or "1.0"})


def _plain_web(folder):
    web = _web_root(folder)
    if not web:
        return None
    pkg = _json(folder / "package.json")
    label = pkg.get("name") or folder.name
    return Plan("web", "Web app (source)", f"HTML page {(_relname(web, folder))}/index.html.",
                data={"rootdir": web, "start": "index.html", "fullscreen": False, "orientation": "any",
                      "allow": [], "label": label, "package": _slug(label),
                      "version": pkg.get("version") or "1.0"})


def _relname(d, folder):
    try:
        r = d.resolve().relative_to(folder.resolve()).as_posix()
        return r if r != "." else "."
    except ValueError:
        return d.name


def detect_src(folder, url=None):
    folder = Path(folder)
    if not folder.is_dir():
        raise ConvertError(f"{folder} is not a folder.")
    if url:
        if not re.match(r"https?://", url):
            raise ConvertError("The website address has to start with http:// or https://")
        return Plan("url", "Website app", f"Shows {url}.",
                    data={"rootdir": None, "start": "index.html", "url": url, "fullscreen": False,
                          "orientation": "any", "allow": [], "label": folder.name,
                          "package": _slug(folder.name), "version": "1.0"})
    for probe in (_capacitor, _cordova, _plain_web):
        plan = probe(folder)
        if plan:
            return plan
    raise ConvertError(
        "No web app was found in this folder. This builder makes iOS apps from a web app's source "
        "(plain HTML/JS, Cordova or Capacitor): it needs an index.html, or a built www/dist/build folder "
        "that holds one. Android (Java/Kotlin), Flutter, React Native and native Swift source can't be "
        "built this way.")


def _copy_web(root, www, warnings, log):
    www.mkdir(parents=True, exist_ok=True)
    seen, count = {}, 0
    files = [p for p in root.rglob("*") if p.is_file()]
    for p in files:
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        relposix = rel.as_posix()
        low = relposix.lower()
        if low in seen and seen[low] != relposix:
            raise ConvertError(f"Two files differ only in upper/lower case ({relposix}); rename one.")
        seen[low] = relposix
        if not _host_path(relposix):
            warnings.append(f"Skipped a file with a name iOS can't store: {relposix}")
            continue
        out = _safe_join(www, relposix)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(p.read_bytes())
        count += 1
    if count == 0:
        raise ConvertError("The web folder is empty.")
    log(f"Copied {count} web files")


def _icon_candidates(folder, root):
    out, sizes = [], []
    for base in (root, folder):
        for pat in ICON_GLOBS:
            for p in sorted(base.glob(pat)):
                if p.is_file() and p.suffix.lower() == ".png" and p not in [c[2] for c in sizes]:
                    sizes.append((p.stat().st_size, p.read_bytes, p))
    for _, read, _p in sorted(sizes, key=lambda x: -x[0])[:6]:
        out.append(("bitmap", read()))
    return out


def _patch_plist(app, plan, bid, label, version):
    path = app / "Info.plist"
    p = plistlib.loads(path.read_bytes())
    for k in ("CFBundleIconName", "CFBundleIcons", "CFBundleIcons~ipad", "CFBundleIconFiles",
              "CFBundleDocumentTypes", "UTExportedTypeDeclarations", "UTImportedTypeDeclarations",
              "CFBundleURLTypes"):
        p.pop(k, None)
    if host_is_simulator(app):
        p.pop("UIRequiredDeviceCapabilities", None)
    orient = ORIENT[plan.data.get("orientation", "any")]
    p.update({
        "CFBundleIdentifier": bid, "CFBundleName": label[:30], "CFBundleDisplayName": label,
        "CFBundleShortVersionString": version, "CFBundleVersion": "1",
        "MinimumOSVersion": "15.0",
        "UISupportedInterfaceOrientations": orient, "UISupportedInterfaceOrientations~ipad": orient,
        "UIFileSharingEnabled": True, "LSSupportsOpeningDocumentsInPlace": True, "UIRequiresFullScreen": True,
        "CFBundleIcons": {"CFBundlePrimaryIcon": {
            "CFBundleIconFiles": ["Icon29", "Icon40", "Icon60"], "UIPrerenderedIcon": True}},
        "CFBundleIcons~ipad": {"CFBundlePrimaryIcon": {
            "CFBundleIconFiles": ["Icon29", "Icon40", "Icon60", "Icon76", "Icon83.5"]}},
    })
    path.write_bytes(plistlib.dumps(p))
    for s in app.glob("*.lproj/InfoPlist.strings"):
        s.unlink()


def build_src(folder, out=None, fmt="tipa", url=None, bid=None, name=None, host=None,
              log=print):
    """Build one source folder into a .tipa/.ipa. Returns (plan, [paths])."""
    folder = Path(folder)
    plan = detect_src(folder, url)
    label = name or plan.data["label"]
    version = plan.data.get("version", "1.0")
    log(f"{label} {version}")
    log(f"Type: {plan.title}")
    host_zip = Path(host) if host else hosts.ensure(plan, log)
    bid = bid or _bundle_id(plan.data["package"])
    if not re.fullmatch(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", bid):
        raise ConvertError(f"'{bid}' isn't a valid iOS bundle identifier.")

    with tempfile.TemporaryDirectory(prefix="apktoipa-src-") as tmp:
        with zipfile.ZipFile(host_zip) as z:
            z.extractall(tmp)
        app = next(Path(tmp).glob("*.app"))
        www = app / "www"
        if www.exists():
            shutil.rmtree(www)
        root = plan.data.get("rootdir")
        if root is not None:
            _copy_web(root, www, plan.warnings, log)
            nb = root / "native-bridge.js"
            if nb.is_file():
                (app / "native-bridge.js").write_bytes(nb.read_bytes())
        else:
            www.mkdir()
        cfg = {"kind": plan.kind, "start": plan.data.get("start", "index.html"), "url": plan.data.get("url"),
               "fullscreen": bool(plan.data.get("fullscreen")), "orientation": plan.data["orientation"],
               "allow": plan.data.get("allow", []), "label": label, "package": plan.data["package"],
               "version": version, "build": "1", "config": {}}
        (app / "a2i.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        for f, data in icons.render(_icon_candidates(folder, root or folder), label).items():
            (app / f).write_bytes(data)
        shutil.rmtree(app / "_CodeSignature", ignore_errors=True)
        _patch_plist(app, plan, bid, label, version)
        codesign.sign_app(app, {"application-identifier": bid, "keychain-access-groups": [bid]})
        exe = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleExecutable"]

        dest = Path(out) if out else folder.parent / folder.name
        if dest.is_dir():
            dest = dest / safe_filename(f"{label} {version}")
        elif dest.suffix.lower() in (".ipa", ".tipa"):
            fmt = dest.suffix.lower()[1:]
            dest = dest.with_suffix("")
        dest.parent.mkdir(parents=True, exist_ok=True)
        paths = []
        for ext in (("tipa", "ipa") if fmt == "both" else (fmt,)):
            target = dest.with_name(dest.name + "." + ext)
            if paths:
                shutil.copyfile(paths[0], target)
            else:
                part = target.with_name(target.name + ".part")
                _zip(app, part, exe)
                part.replace(target)
            paths.append(target)
    for w in plan.warnings:
        log("Warning: " + w)
    for p in paths:
        log(f"Saved {p} ({p.stat().st_size / 1048576:.1f} MB)")
    return plan, paths
