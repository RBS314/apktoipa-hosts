import argparse
import os
import sys

from . import ConvertError, __version__, ble
from .apk import Apk
from .build import convert
from .detect import detect
from .srcbuild import build_src, detect_src


def main():
    for s in (sys.stdout, sys.stderr):
        if s and hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="apktoipa", description="Convert portable APKs to .tipa/.ipa. "
                                 "Run without arguments to open the window.")
    ap.add_argument("apk", nargs="*", help=".apk/.apks/.apkm/.xapk, or a folder of web source")
    ap.add_argument("-o", "--out", help="output folder or file")
    ap.add_argument("-f", "--format", choices=("tipa", "ipa", "both"), default="tipa")
    ap.add_argument("--check", action="store_true", help="only say whether the APK can be converted")
    ap.add_argument("--ble", action="store_true", help="report BLE advertising in an APK (offline)")
    ap.add_argument("--ble-log", metavar="REMOTE.json", help="read button signals from an Android "
                    "btsnoop_hci.log (given instead of an APK) into this file (offline)")
    ap.add_argument("--url", help="make an app that shows this website, with the APK's name and icon")
    ap.add_argument("--name", help="app name on the home screen")
    ap.add_argument("--bundle-id", help="iOS bundle identifier")
    ap.add_argument("--host", help="use this host .zip (for testing)")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args()
    if not a.apk:
        from .gui import run
        return run()
    failed = 0
    for path in a.apk:
        try:
            if a.ble:
                print("\n".join(ble.describe(ble.scan(Apk(path)))))
            elif a.ble_log:
                items, presses, notes = ble.read_log(path, a.ble_log)
                print(f"{presses} presses, {len(items)} different signals" + (f", saved to {a.ble_log}" if items else ""))
                for n in notes:
                    print("Note: " + n)
            elif a.check and os.path.isdir(path):
                plan = detect_src(path, a.url)
                print(f"YES  {plan.data['label']}: {plan.title}. {plan.detail}")
                for w in plan.warnings:
                    print("     Warning: " + w)
            elif a.check:
                apk = Apk(path)
                plan = detect(apk, a.url)
                print(f"{'YES' if plan.supported else 'NO '}  {apk.label}: {plan.title}. {plan.detail}")
                for w in plan.warnings:
                    print("     Warning: " + w)
                failed += not plan.supported
            elif os.path.isdir(path):
                build_src(path, a.out, a.format, a.url, a.bundle_id, a.name, a.host)
            else:
                convert(path, a.out, a.format, a.url, a.bundle_id, a.name, a.host)
        except ConvertError as e:
            failed += 1
            print(f"FAILED  {path}\n  {e}", file=sys.stderr)
    return 1 if failed else 0


sys.exit(main())
