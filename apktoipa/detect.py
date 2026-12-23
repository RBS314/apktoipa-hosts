"""Work out what an APK is made of, and whether it can become an iOS app."""
import json
import re
from dataclasses import dataclass, field

from . import ConvertError


@dataclass
class Plan:
    kind: str                 # cordova | capacitor | web | url | love | godot | unsupported
    title: str
    detail: str = ""
    warnings: list = field(default_factory=list)
    data: dict = field(default_factory=dict)

    @property
    def supported(self):
        return self.kind != "unsupported"


# library / asset marker -> (name, reason)
BLOCKED = [
    (r"lib/[^/]+/lib(unity|il2cpp)\.so$", "Unity game",
     "The game code is compiled for Android and Unity's iOS player isn't in the APK. "
     "Only the developer can re-export it for iOS from the Unity project."),
    (r"lib/[^/]+/libUE4\.so$|lib/[^/]+/libUnreal\.so$", "Unreal Engine game",
     "The game code is compiled into an Android-only library."),
    (r"lib/[^/]+/libflutter\.so$", "Flutter app",
     "Release builds hold machine code compiled for Android's Flutter engine, with no portable Dart code."),
    (r"assets/index\.android\.bundle$|lib/[^/]+/libreactnativejni\.so$", "React Native app",
     "Its JavaScript depends on native Android modules and on one exact React Native build."),
    (r"lib/[^/]+/libyoyo\.so$", "GameMaker game",
     "GameMaker's iOS runner is proprietary and has to come from the developer's GameMaker license."),
    (r"lib/[^/]+/lib(monodroid|xamarin-app|monosgen-2\.0)\.so$", ".NET / Xamarin app",
     "Its screens are built on Android's own UI classes."),
    (r"lib/[^/]+/libcocos2d[^/]*\.so$|lib/[^/]+/libcocos\.so$", "Cocos2d-x game",
     "The game engine and code are compiled into an Android-only library."),
    (r"lib/[^/]+/libgdx[^/]*\.so$", "libGDX game", "The game is Java bytecode built on Android's runtime."),
    (r"lib/[^/]+/librenpython\.so$", "Ren'Py game",
     "Its scripts need the matching Ren'Py iOS build, which this converter doesn't include."),
]


def _json(apk, name):
    try:
        v = json.loads(apk.read(name).decode("utf-8-sig"))
        return v if isinstance(v, dict) else {}
    except (ValueError, KeyError):
        return {}


def _cordova_plugins(apk, root):
    """Android service names from config.xml plus the JS module ids that are shipped."""
    f = root + "cordova_plugins.js"
    if not apk.has(f):
        return []
    text = apk.read(f).decode("utf-8", "replace")
    m = re.search(r"module\.exports\.metadata\s*=\s*(\{.*?\})", text, re.S)
    if m:
        try:
            return sorted(json.loads(m.group(1)))
        except ValueError:
            pass
    return sorted(set(re.findall(r'"pluginId":\s*"([^"]+)"', text)))


# Plugins the iOS host implements (or that are pure JavaScript).
HANDLED = {
    "cordova-plugin-device", "cordova-plugin-dialogs", "cordova-plugin-file", "cordova-plugin-inappbrowser",
    "cordova-plugin-network-information", "cordova-plugin-splashscreen", "cordova-plugin-statusbar",
    "cordova-plugin-vibration", "cordova-plugin-whitelist", "cordova-plugin-x-toast",
    "cordova-plugin-x-socialsharing", "cordova-sqlite-storage", "cordova-plugin-nativestorage",
    "cordova-plugin-insomnia", "cordova-plugin-screen-orientation", "es6-promise-plugin",
    "cordova-plugin-battery-status", "cordova-plugin-fullscreen", "cordova-plugin-androidx",
    "cordova-plugin-androidx-adapter", "cordova-clipboard", "cordova-plugin-app-version",
    "cordova-plugin-geolocation", "cordova-plugin-console", "cordova-plugin-appversion",
    "cordova-plugin-advanced-http", "cordova-plugin-crosswalk-webview", "cordova-plugin-ionic-webview",
    "cordova-plugin-ionic-keyboard", "cordova-plugin-keyboard", "ionic-plugin-keyboard", "cordova-plugin-exitapp",
}
CAP_HANDLED = {
    "@capacitor/app", "@capacitor/browser", "@capacitor/clipboard", "@capacitor/device", "@capacitor/dialog",
    "@capacitor/filesystem", "@capacitor/haptics", "@capacitor/keyboard", "@capacitor/network",
    "@capacitor/preferences", "@capacitor/storage", "@capacitor/screen-orientation", "@capacitor/share",
    "@capacitor/splash-screen", "@capacitor/status-bar", "@capacitor/toast", "@capacitor/geolocation",
    "@capacitor/screen-reader", "@capacitor/text-zoom", "@capacitor/camera", "@capacitor/motion",
}


def _web_version_warnings(apk, plan):
    if any(n.endswith("firebase-messaging.properties") for n in apk.names()):
        plan.warnings.append("Push notifications use Google's Android service and won't arrive.")
    if any("billing" in p.lower() for p in apk.permissions):
        plan.warnings.append("In-app purchases use Google Play and won't work.")


def _cordova(apk):
    for root in ("assets/www/", "assets/public/"):
        if apk.has(root + "cordova.js"):
            break
    else:
        return None
    start, fullscreen, orientation, allow = "index.html", False, apk.orientation, []
    # Resource shrinkers may rename res/xml/config.xml, so find it through the table.
    ref = apk.res.by_name("xml/config")
    cfg_name = apk.res.first(ref) if ref is not None else "res/xml/config.xml"
    try:
        cfg = apk.xml(cfg_name) if isinstance(cfg_name, str) else None
    except ValueError:
        cfg = None
    if cfg is not None:
        for el in cfg.iter():
            if el.tag == "content" and el.get("src"):
                start = str(el.get("src"))
            elif el.tag == "preference":
                k, v = str(el.get("name", "")).lower(), str(el.get("value", "")).lower()
                if k == "fullscreen":
                    fullscreen = v == "true"
                elif k == "orientation" and v in ("portrait", "landscape"):
                    orientation = v
            elif el.tag == "allow-navigation" and el.get("href"):
                allow.append(str(el.get("href")))
    p = Plan("cordova", "Cordova app", "HTML/JavaScript app with the Cordova bridge.",
             data={"root": root, "start": start, "fullscreen": fullscreen,
                   "orientation": orientation, "allow": allow})
    unknown = [x for x in _cordova_plugins(apk, root) if x not in HANDLED]
    if unknown:
        p.warnings.append("These Android plugins have no iOS counterpart here, so their features will report "
                          "an error: " + ", ".join(unknown))
    return p


def _capacitor(apk):
    if not apk.has("assets/capacitor.config.json") or not apk.has("assets/public/index.html"):
        return None
    cfg = _json(apk, "assets/capacitor.config.json")
    server = cfg.get("server") or {}
    p = Plan("capacitor", "Capacitor / Ionic app", "HTML/JavaScript app with the Capacitor bridge.",
             data={"root": "assets/public/", "start": "index.html", "fullscreen": False, "config": cfg,
                   "orientation": apk.orientation, "allow": server.get("allowNavigation") or []})
    if server.get("url"):
        p.data["url"] = server["url"]
    plugins = []
    if apk.has("assets/capacitor.plugins.json"):
        try:
            plugins = [x.get("pkg", "?") for x in json.loads(apk.read("assets/capacitor.plugins.json"))]
        except ValueError:
            pass
    unknown = [x for x in plugins if x not in CAP_HANDLED]
    if unknown:
        p.warnings.append("These plugins have no native iOS counterpart here. They use their web version if they "
                          "have one, otherwise the feature won't work: " + ", ".join(unknown))
    if not apk.has("assets/native-bridge.js"):
        p.warnings.append("This is an old Capacitor app without a bundled bridge; native plugins won't work.")
    return p


def _twa(apk):
    meta = apk.meta()
    url = next((v for k, v in meta.items() if k.endswith("DEFAULT_URL") and isinstance(v, str)), None)
    if url and url.startswith("http"):
        return Plan("url", "Website app (Trusted Web Activity)", f"Shows {url} full screen.",
                    data={"url": url, "orientation": apk.orientation, "fullscreen": False})
    return None


def _love(apk):
    if not any(n.endswith("/liblove.so") for n in apk.names("lib/")):
        return None
    if apk.has("assets/game.love"):
        return Plan("love", "LÖVE game", "Lua game for the LÖVE engine.",
                    data={"love": "assets/game.love", "orientation": apk.orientation})
    if apk.has("assets/main.lua"):
        return Plan("love", "LÖVE game", "Lua game for the LÖVE engine.",
                    data={"tree": "assets/", "orientation": apk.orientation})
    return Plan("unsupported", "LÖVE player", "This is the LÖVE engine without a game inside.")


def godot_version(blob):
    """(version string, is_mono) from the engine library, e.g. ('4.3', False)."""
    m = re.search(rb"(?<![\d.])([34]\.\d{1,2}(?:\.\d{1,2})?)\.(stable|beta\d*|rc\d*|dev\d*)((?:\.mono)?)\.\w+", blob)
    if not m:
        return None, None, False
    return m.group(1).decode(), m.group(2).decode(), bool(m.group(3))


def _godot(apk):
    libs = [n for n in apk.names("lib/") if n.endswith("/libgodot_android.so")]
    if not libs:
        return None
    no = lambda why: Plan("unsupported", "Godot game", why)
    libs.sort(key=lambda n: "arm64" not in n)
    version, channel, mono = godot_version(apk.read(libs[0]))
    if not version:
        return no("The engine version can't be identified; it is probably a custom Godot build.")
    if mono or apk.names("assets/dotnet/") or apk.names("assets/.mono/"):
        return no(f"Godot {version} with C#. Its .NET code would have to be recompiled for iOS.")
    if channel != "stable":
        return no(f"Godot {version} {channel}. Only stable engine releases have matching iOS builds.")
    pck = next((n for n in apk.names("assets/") if n.endswith(".pck") and n.count("/") == 1), None)
    if not pck and not apk.has("assets/project.binary"):
        if apk.has("assets/assets.sparsepck"):
            return no("The game's data is encrypted by its developer.")
        return no("The game data isn't inside the APK (it may be a separate .obb download).")
    names = apk.names("assets/")
    probe = [n for n in names if n.endswith((".gdc", ".gde", ".scn", ".res"))][:20]
    if any(n.endswith(".gde") for n in probe) or any(apk.read(n)[:4] in (b"GDEC", b"GDEN") for n in probe):
        return no("The game's scripts are encrypted by its developer.")
    plan = Plan("godot", f"Godot {version} game", "Godot project data for the open-source Godot engine.",
                data={"version": version, "pck": pck, "orientation": apk.orientation})
    ext = [n for n in names if n.endswith((".gdextension", ".gdnlib"))]
    if ext:
        plan.warnings.append("The game uses native add-ons built only for Android ("
                             + ", ".join(n.rsplit("/", 1)[-1] for n in ext[:5])
                             + "). It may not start, or parts may be missing.")
    return plan


def _plain_web(apk):
    """A hand-written Activity that shows bundled HTML in a WebView."""
    pages = [n for n in apk.names("assets/") if n.lower().endswith((".html", ".htm"))]
    # Native apps often bundle some HTML (help, a web UI for remote control, card templates).
    # Only a small app whose own code opens the page by its full address counts as a web app.
    if not pages or sum(1 for _ in apk.manifest.iter("activity")) > 5:
        return None
    named = []
    for prefix in (b"file:///android_asset/", b"https://appassets.androidplatform.net/assets/"):
        for u in apk.dex_strings(re.escape(prefix) + rb"[\w./%\-]*"):
            path = "assets/" + u.decode().removeprefix(prefix.decode())
            if path in pages:
                named.append(path)
            elif path.endswith("/") and path + "index.html" in pages:
                named.append(path + "index.html")
    pick = sorted(named, key=lambda n: ("index" not in n.lower(), n.count("/"), len(n)))
    if not pick:
        return None
    # A licence or help page inside an ordinary app is not a web app.
    root = pick[0].rsplit("/", 1)[0] + "/"
    if not any(n.endswith(".js") for n in apk.names(root)) and b"<script" not in apk.read(pick[0]).lower():
        return None
    if re.search(r"licen[sc]e|privacy|about|help|changelog|notice|terms", pick[0], re.I):
        return None
    # The APK root is kept so ../ and /android_asset/ links still resolve.
    p = Plan("web", "HTML app in a WebView", f"Bundled web page {pick[0]}.",
             data={"root": "assets/", "start": pick[0].removeprefix("assets/"),
                   "orientation": apk.orientation, "fullscreen": False})
    if apk.dex_strings(rb"addJavascriptInterface"):
        p.warnings.append("The page may call custom Java code in the app. Those calls can't be converted, "
                          "so test the features you care about.")
    return p


def detect(apk, url=None):
    if url:
        if not re.match(r"https?://", url):
            raise ConvertError("The website address has to start with http:// or https://")
        return Plan("url", "Website app", f"Shows {url}.",
                    data={"url": url, "orientation": apk.orientation, "fullscreen": False})
    # Cordova/Capacitor come first: their APKs can carry unrelated native libraries.
    for probe in (_capacitor, _cordova, _love, _godot, _twa):
        plan = probe(apk)
        if plan:
            if plan.kind in ("cordova", "capacitor"):
                _web_version_warnings(apk, plan)
            return plan
    for pattern, name, why in BLOCKED:
        if any(re.search(pattern, n) for n in apk.index):
            return Plan("unsupported", name, why)
    plan = _plain_web(apk)
    if plan:
        return plan
    return Plan("unsupported", "Native Android app (Java/Kotlin)",
                "Its code and screens run on Android's own runtime and UI system, which iOS doesn't have. "
                "No converter can turn it into an iOS app; it has to be rewritten from source.")
