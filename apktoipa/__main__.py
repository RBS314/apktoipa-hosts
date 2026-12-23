import argparse
import sys

from . import ConvertError, __version__
from .apk import Apk
from .build import convert
from .detect import detect


def main():
    for s in (sys.stdout, sys.stderr):
        if s and hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="apktoipa", description="Convert portable APKs to .tipa/.ipa. "
                                 "Run without arguments to open the window.")
    ap.add_argument("apk", nargs="*", help=".apk, .apks, .apkm or .xapk")
    ap.add_argument("-o", "--out", help="output folder or file")
    ap.add_argument("-f", "--format", choices=("tipa", "ipa", "both"), default="tipa")
    ap.add_argument("--check", action="store_true", help="only say whether the APK can be converted")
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
            if a.check:
                apk = Apk(path)
                plan = detect(apk, a.url)
                print(f"{'YES' if plan.supported else 'NO '}  {apk.label}: {plan.title}. {plan.detail}")
                for w in plan.warnings:
                    print("     Warning: " + w)
                failed += not plan.supported
            else:
                convert(path, a.out, a.format, a.url, a.bundle_id, a.name, a.host)
        except ConvertError as e:
            failed += 1
            print(f"FAILED  {path}\n  {e}", file=sys.stderr)
    return 1 if failed else 0


sys.exit(main())
