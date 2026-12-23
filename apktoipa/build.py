"""Combine an APK's content with an iOS host app and write the .tipa / .ipa."""
import io
import json
import plistlib
import re
import shutil
import struct
import tempfile
import zipfile
from pathlib import Path

from . import ConvertError, codesign, hosts, icons, pck
from .apk import Apk
from .detect import detect

ORIENT = {
    "portrait": ["UIInterfaceOrientationPortrait"],
    "landscape": ["UIInterfaceOrientationLandscapeRight", "UIInterfaceOrientationLandscapeLeft"],
    "any": ["UIInterfaceOrientationPortrait", "UIInterfaceOrientationLandscapeRight",
            "UIInterfaceOrientationLandscapeLeft"],
}
TEXT = (".html", ".htm", ".js", ".mjs", ".css", ".json", ".svg", ".xml")


def bundle_id(package):
    # iOS allows only letters, digits, "-" and ".". The suffix avoids replacing a real
    # App Store app that uses the same identifier.
    parts = [re.sub(r"[^A-Za-z0-9-]", "-", p) for p in package.split(".") if p]
    return ".".join(parts) + ".apk2ipa"


def safe_filename(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip(" .") or "app"


def _safe_join(base, rel):
    """APK entry names are untrusted; keep every write inside the bundle."""
    base = Path(base).resolve()
    out = (base / rel).resolve()
    if base != out and base not in out.parents:
        raise ConvertError(f"The APK contains an unsafe file name: {rel}")
    return out


def _host_path(rel):
    # NTFS can't hold these characters, so such files go straight into the zip instead.
    return not re.search(r'[<>:"|?*\\\x00-\x1f]|[ .](/|$)', rel)


def _web_text(data, asset_root):
    s = data
    s = s.replace(b"file:///android_asset/" + asset_root, b"/")
    return s.replace(b"file:///android_asset/", b"/_assets/")


def _web(apk, plan, app, log):
    d = plan.data
    cfg = {"kind": plan.kind, "start": d.get("start", "index.html"), "url": d.get("url"),
           "fullscreen": bool(d.get("fullscreen")), "orientation": d["orientation"],
           "allow": d.get("allow", []), "label": apk.label, "package": apk.package,
           "version": apk.version, "build": apk.version_code, "config": d.get("config", {})}
    www = app / "www"
    if www.exists():
        shutil.rmtree(www)
    www.mkdir()
    count = 0
    if d.get("root"):
        root = d["root"].encode().removeprefix(b"assets/")
        seen = {}
        for n in apk.names(d["root"]):
            rel = n[len(d["root"]):]
            if rel.lower() in seen and seen[rel.lower()] != rel:
                raise ConvertError(f"Two files differ only in upper/lower case ({rel}); run the converter in WSL.")
            seen[rel.lower()] = rel
            if not _host_path(rel):
                plan.warnings.append(f"Skipped a file with a name Windows can't store: {rel}")
                continue
            data = apk.read(n)
            if rel.lower().endswith(TEXT):
                data = _web_text(data, root)
            out = _safe_join(www, rel)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            count += 1
        if apk.has("assets/native-bridge.js"):
            (app / "native-bridge.js").write_bytes(apk.read("assets/native-bridge.js"))
        log(f"Copied {count} web files")
    (app / "a2i.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")


def _love(apk, plan, app, log):
    for old in app.glob("*.love"):
        old.unlink()
    if "love" in plan.data:
        data = apk.read(plan.data["love"])
    else:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n in apk.names("assets/"):
                z.writestr(n[len("assets/"):], apk.read(n))
        data = buf.getvalue()
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ConvertError("The game.love file inside the APK is damaged.")
    if not {"main.lua", "main.luac"} & set(z.namelist()):
        raise ConvertError("The LÖVE game has no main.lua.")
    if any(n.lower().endswith((".so", ".dll")) for n in z.namelist()):
        plan.warnings.append("The game loads Android/Windows native libraries, which won't load on iOS.")
    (app / "game.love").write_bytes(data)
    log(f"Added the game ({len(data) // 1024} KB)")


def _godot(apk, plan, app, log):
    exe = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleExecutable"]
    engine = tuple(int(x) for x in (plan.data["version"] + ".0").split(".")[:3])
    if plan.data.get("pck"):
        data = apk.read(plan.data["pck"])
        if data[:4] != b"GDPC":
            raise ConvertError("The game's .pck file is encrypted or damaged.")
    else:
        skip = ("_cl_", "assets.sparsepck")
        files = {n[len("assets/"):]: apk.read(n) for n in apk.names("assets/") if n[len("assets/"):] not in skip}
        data = pck.build(files, engine)
        log(f"Rebuilt the game data ({len(files)} files)")
    for old in app.glob("*.pck"):
        old.unlink()
    (app / f"{exe}.pck").write_bytes(data)


def host_is_simulator(app):
    """True if the host's main executable is an iOS Simulator build (LC_BUILD_VERSION platform 7).

    Simulator hosts are x86_64 (Intel runners) or arm64 (Apple Silicon); a device-only
    'arm64' in UIRequiredDeviceCapabilities makes an x86_64 simulator refuse to open the app.
    """
    app = Path(app)
    try:
        exe = app / plistlib.loads((app / "Info.plist").read_bytes())["CFBundleExecutable"]
        b = exe.read_bytes()
    except (OSError, KeyError):
        return False
    if b[:4] != b"\xcf\xfa\xed\xfe" or len(b) < 20:
        return False
    off = 32
    for _ in range(struct.unpack_from("<I", b, 16)[0]):
        if off + 12 > len(b):
            break
        cmd, size = struct.unpack_from("<II", b, off)
        if cmd == 0x32 and struct.unpack_from("<I", b, off + 8)[0] == 7:  # LC_BUILD_VERSION, PLATFORM_IOSSIMULATOR
            return True
        if size == 0:
            break
        off += size
    return False


def _patch_plist(app, apk, plan, bid):
    path = app / "Info.plist"
    p = plistlib.loads(path.read_bytes())
    for k in ("CFBundleIconName", "CFBundleIcons", "CFBundleIcons~ipad", "CFBundleIconFiles",
              "CFBundleDocumentTypes", "UTExportedTypeDeclarations", "UTImportedTypeDeclarations",
              "CFBundleURLTypes"):
        p.pop(k, None)
    if host_is_simulator(app):
        p.pop("UIRequiredDeviceCapabilities", None)
    orient = ORIENT[plan.data["orientation"]]
    p.update({
        "CFBundleIdentifier": bid, "CFBundleName": apk.label[:30], "CFBundleDisplayName": apk.label,
        "CFBundleShortVersionString": apk.version, "CFBundleVersion": apk.version_code,
        "MinimumOSVersion": min(p.get("MinimumOSVersion", "15.0"), "15.0",
                                key=lambda v: [int(x) for x in v.split(".")]),
        "UISupportedInterfaceOrientations": orient, "UISupportedInterfaceOrientations~ipad": orient,
        "UIFileSharingEnabled": True, "LSSupportsOpeningDocumentsInPlace": True, "UIRequiresFullScreen": True,
        "CFBundleIcons": {"CFBundlePrimaryIcon": {
            "CFBundleIconFiles": ["Icon29", "Icon40", "Icon60"], "UIPrerenderedIcon": True}},
        "CFBundleIcons~ipad": {"CFBundlePrimaryIcon": {
            "CFBundleIconFiles": ["Icon29", "Icon40", "Icon60", "Icon76", "Icon83.5"]}},
    })
    path.write_bytes(plistlib.dumps(p))
    # Localised names would override the app's real name.
    for s in app.glob("*.lproj/InfoPlist.strings"):
        s.unlink()


def _zip(app, out, exe):
    macho = {exe}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(app.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(app).as_posix()
            zi = zipfile.ZipInfo(f"Payload/{app.name}/{rel}", (2024, 1, 1, 0, 0, 0))
            zi.create_system = 3    # Unix, so the executable bit survives
            runnable = rel in macho or f.suffix == ".dylib" or codesign._is_macho(f)
            zi.external_attr = (0o100755 if runnable else 0o100644) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, f.read_bytes())


def convert(apk_path, out=None, fmt="tipa", url=None, bid=None, name=None, host=None,
            log=print, allow_build=True):
    """Convert one APK. Returns (plan, [output paths]). Raises ConvertError if it can't be done."""
    apk = Apk(apk_path)
    if name:
        apk.name_override = name
    plan = detect(apk, url)
    log(f"{apk.label} {apk.version} ({apk.package})")
    log(f"Type: {plan.title}")
    if not plan.supported:
        raise ConvertError(f"{plan.title}: can't be converted. {plan.detail}")
    host_zip = Path(host) if host else hosts.ensure(plan, log, allow_build)
    bid = bid or bundle_id(apk.package)
    if not re.fullmatch(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", bid):
        raise ConvertError(f"'{bid}' isn't a valid iOS bundle identifier.")

    with tempfile.TemporaryDirectory(prefix="apktoipa-") as tmp:
        with zipfile.ZipFile(host_zip) as z:
            z.extractall(tmp)
        app = next(Path(tmp).glob("*.app"))
        {"love": _love, "godot": _godot}.get(plan.kind, _web)(apk, plan, app, log)
        for f, data in icons.render(apk.icon_candidates(), apk.label).items():
            (app / f).write_bytes(data)
        shutil.rmtree(app / "_CodeSignature", ignore_errors=True)
        _patch_plist(app, apk, plan, bid)
        codesign.sign_app(app, {"application-identifier": bid, "keychain-access-groups": [bid]})
        exe = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleExecutable"]
        dest = Path(out) if out else Path(apk_path).with_suffix("")
        if dest.is_dir():
            dest = dest / safe_filename(f"{apk.label} {apk.version}")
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
                part.replace(target)    # never leave a half-written app behind
            paths.append(target)
    for w in plan.warnings:
        log("Warning: " + w)
    for p in paths:
        log(f"Saved {p} ({p.stat().st_size / 1048576:.1f} MB)")
    return plan, paths
