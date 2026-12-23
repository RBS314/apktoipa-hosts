"""Print what the converter thinks of every APK in a folder; crashes are failures."""
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from apktoipa import ConvertError, icons  # noqa: E402
from apktoipa.apk import Apk  # noqa: E402
from apktoipa.detect import detect  # noqa: E402

bad = 0
for p in sorted(Path(sys.argv[1]).glob("*.apk")):
    try:
        a = Apk(p)
        d = detect(a)
        c = a.icon_candidates()
        icons.master(c, a.label)
        print(f"{'YES' if d.supported else 'no '} {p.stem} | {a.label} {a.version} | {d.title} | "
              f"{a.orientation} | icon={c[0][0] if c else 'NONE'} | {d.data.get('start', '')} | {' / '.join(d.warnings)}")
    except ConvertError as e:
        print(f"ERR {p.stem}: {e}")
    except Exception:
        bad = 1
        print(f"CRASH {p.stem}\n{traceback.format_exc()}")
sys.exit(bad)
