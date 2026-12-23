# APK to IPA

Turns Android apps **whose content is portable** into real iOS apps (`.tipa` or `.ipa`) for jailbroken or
TrollStore devices on iOS 15 and later. Runs on Windows; no Mac needed.

## Use it

Double-click `ApkToIpa.bat`, choose an APK and press **Convert**. You can also drop an APK onto the .bat file.
Copy the result to the iPhone and open it with TrollStore (`.tipa`), or install the `.ipa` with AppSync Unified.

```
.venv\Scripts\python -m apktoipa game.apk -o C:\out          convert
.venv\Scripts\python -m apktoipa --check *.apk               only say if it can work
.venv\Scripts\python -m apktoipa app.apk --url https://...   make an app that shows a website
```

`.apk`, `.apks`, `.apkm` and `.xapk` files are accepted.

## From a source folder (no APK)

Give it a **folder of web source** instead of an APK and it builds the same iOS app. In the window, use the
**Folder...** button; on the command line, just pass the folder:

```
.venv\Scripts\python -m apktoipa C:\path\to\my-web-app -o C:\out    build a folder
.venv\Scripts\python -m apktoipa --check C:\path\to\my-web-app      only say what it found
```

It auto-detects the folder and picks the build root for you:

| Folder holds | Detected as |
|---|---|
| `capacitor.config.json`/`.ts`, or a `@capacitor/*` dependency | Capacitor / Ionic app (uses `webDir`) |
| `config.xml` with a Cordova `<widget>` and a `www/` folder | Cordova app |
| an `index.html` (at the root, or in `www`/`dist`/`build`/`public`/...) | plain web app |

`node_modules`, `.git`, `platforms` and other build junk are skipped. The app's name, version and bundle id come
from the project files when present, and `--name` / `--bundle-id` override them. Only **web** source builds this way
— Android (Java/Kotlin), Flutter, React Native and native Swift source can't be turned into an iOS app by a tool.

## What can be converted

| APK made with | Result |
|---|---|
| Cordova / PhoneGap | Yes. Common plugins are supported (files, SQLite, dialogs, network, status bar, share, ...) |
| Capacitor / Ionic | Yes, with the common official plugins |
| Plain HTML app in a WebView | Yes, unless it relies on custom Java code |
| Website wrapper (TWA) | Yes |
| LÖVE (Lua) games | Yes, for LÖVE 11 |
| Godot 3 / 4 games | Yes, unless they use C#, encryption or native add-ons |
| Java/Kotlin, Unity, Unreal, Flutter, React Native, GameMaker | **No.** Their code is compiled for Android. The converter says so and stops |

There is no way around the last row: iOS has no Android runtime, and those apps hold no code iOS could run.

Google Play services (sign-in, push, purchases, ads) and Bluetooth plugins don't work in converted apps.

## Bluetooth remotes (BLE advertisements)

These commands run offline and upload nothing:

```
.venv\Scripts\python -m apktoipa --ble app.apk                             how the app advertises (Kotlin, Java, C++)
.venv\Scripts\python -m apktoipa btsnoop_hci.log --ble-log remote.json      copy each button's signal from a log
```

The log is Android's own record of what the phone sent (Developer options > Bluetooth HCI snoop log). Signals that
contain a counter or changing code can't be copied this way; the tool points this out when it sees it.

## How it works

1. The APK is read locally (manifest, resources, icon, app type).
2. Its content is placed in a small iOS host app: WebKit with an Android plugin bridge, the LÖVE engine, or Godot.
3. The app is named, given its icon and ad-hoc signed on your PC.

Host apps are compiled once by GitHub Actions and stored as releases of the repository named in `hosts/repo.txt`.
A Godot game needs the same Godot version it was made with. The first game with a new version starts a GitHub
build and waits for it; this needs the GitHub CLI signed in as the repository owner. **APKs are never uploaded.**

## If a converted app misbehaves

- Swipe from the left edge for Android's Back button (web-based apps).
- Web-based apps write a log to `Documents/a2i.log`, visible in the Files app.
- Converted apps get the identifier `<android package>.apk2ipa`, so they never replace an App Store app.

## Development

`tests/test_units.py` runs offline. The `test` workflow builds sample APKs with the real Android toolchains,
converts them, checks the signature with Apple's `codesign` and runs them in the iOS simulator.
