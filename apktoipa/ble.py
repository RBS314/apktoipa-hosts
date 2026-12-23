"""Bluetooth LE advertising: find it in an APK, and read a remote's buttons from an Android Bluetooth log.

Everything here runs offline. Nothing is uploaded, and payloads are written only to the file you name.
"""
import json
import re
import struct
from pathlib import Path

from . import ConvertError

LE = "android/bluetooth/le/"
CALLS = {   # (class, method) -> what it means
    ("BluetoothLeAdvertiser", "startAdvertising"): "legacy",
    ("BluetoothLeAdvertiser", "startAdvertisingSet"): "set",
    ("AdvertisingSet", "setAdvertisingData"): "live updates",
    ("AdvertiseData$Builder", "addManufacturerData"): "manufacturer data",
    ("AdvertiseData$Builder", "addServiceData"): "service data",
    ("AdvertiseData$Builder", "addServiceUuid"): "service UUIDs",
    ("AdvertiseData$Builder", "addServiceSolicitationUuid"): "solicitation UUIDs",
    ("AdvertiseData$Builder", "addTransportDiscoveryData"): "transport discovery data",
    ("AdvertiseData$Builder", "setIncludeDeviceName"): "device name",
    ("BluetoothLeScanner", "startScan"): "scan",
}
FIELDS = ("manufacturer data", "service data", "service UUIDs", "solicitation UUIDs",
          "transport discovery data", "device name")


def dex_methods(b):
    """Yield (class descriptor without L;, method name) for every method a DEX file refers to."""
    if b[:4] != b"dex\n":
        return
    s_n, s_off, t_n, t_off, _pn, _po, _fn, _fo, m_n, m_off = struct.unpack_from("<10I", b, 56)

    def string(i):
        p = struct.unpack_from("<I", b, s_off + 4 * i)[0]
        while b[p] & 0x80:
            p += 1
        p += 1
        return b[p:b.index(b"\0", p)].decode("utf-8", "replace")

    types = {}
    for i in range(m_n):
        cls, _proto, name = struct.unpack_from("<HHI", b, m_off + 8 * i)
        if cls not in types:
            types[cls] = string(struct.unpack_from("<I", b, t_off + 4 * cls)[0])
        c = types[cls]
        if c.startswith("Landroid/bluetooth/"):
            yield c[1:-1], string(name)


def scan(apk):
    """What the app does with BLE advertising, from Kotlin/Java bytecode and C/C++ libraries."""
    found, where = set(), set()
    for n in apk.index:
        if re.fullmatch(r"classes\d*\.dex", n):
            for cls, method in dex_methods(apk.read(n)):
                what = CALLS.get((cls.removeprefix(LE), method))
                if what:
                    found.add(what)
                    where.add("Kotlin/Java")
        elif re.match(r"lib/(arm64-v8a|armeabi-v7a|x86_64|x86)/.*\.so$", n):
            # C++ reaches the same API through JNI, so its names appear as plain strings.
            b = apk.read(n)
            if LE.encode() in b:
                for (cls, method), what in CALLS.items():
                    if (LE + cls).encode() + b"\0" in b and b"\0" + method.encode() + b"\0" in b:
                        found.add(what)
                        where.add("C/C++ (" + n.rsplit("/", 1)[-1] + ")")
    sends = bool(found & {"legacy", "set"})
    fields = [f for f in FIELDS if f in found]
    return {"sends": sends, "scans": "scan" in found, "fields": fields, "where": sorted(where),
            "extended": "set" in found, "live": "live updates" in found}


def describe(r):
    if not r["sends"]:
        if r["scans"]:
            return ["Listens for BLE devices but doesn't send advertisements."]
        return ["No BLE advertising found. If you know the app sends it, its code may be packed or loaded later."]
    out = ["Sends BLE advertisements, from " + " and ".join(r["where"]) + "."]
    out.append("Data is carried in: " + (", ".join(r["fields"]) or "unknown fields") + ".")
    if set(r["fields"]) <= {"service UUIDs", "device name"} and r["fields"]:
        out.append("iPhone: Apple's normal Bluetooth features can probably send this.")
    else:
        out.append("iPhone: needs the raw Bluetooth route, which requires a jailbreak.")
    if r["extended"]:
        out.append("It uses advertising sets. If it sends more than 31 bytes at once, older receivers and the "
                   "raw route may not handle it.")
    if r["live"]:
        out.append("It changes the data while sending, so the signal may include a counter or a state.")
    if r["scans"]:
        out.append("It also listens for replies.")
    return out


# -- Android's btsnoop_hci.log ------------------------------------------------

def commands(b):
    """Yield (seconds, opcode, parameters) for each HCI command the phone sent."""
    if b[:8] != b"btsnoop\0":
        raise ConvertError("This isn't a Bluetooth HCI log (btsnoop_hci.log).")
    link = struct.unpack_from(">I", b, 12)[0]
    if link != 1002:
        raise ConvertError(f"Unsupported Bluetooth log type {link}.")
    off = 16
    while off + 24 <= len(b):
        _orig, size, _flags, _drops, stamp = struct.unpack_from(">4Iq", b, off)
        off += 24
        rec = b[off:off + size]
        off += size
        if len(rec) >= 4 and rec[0] == 1:
            op, n = struct.unpack_from("<HB", rec, 1)
            yield stamp / 1e6, op, rec[4:4 + n]


def adverts(b):
    """Yield (seconds, payload) each time the phone starts, or changes, an advertisement."""
    data, live, parts = {}, {}, {}
    for t, op, p in commands(b):
        changed = None
        if op == 0x2008 and p:                              # LE Set Advertising Data
            data["legacy"] = bytes(p[1:1 + p[0]])
            changed = "legacy"
        elif op == 0x200A and p:                            # LE Set Advertising Enable
            was, live["legacy"] = live.get("legacy"), bool(p[0])
            changed = "legacy" if p[0] and not was else None
        elif op == 0x2037 and len(p) >= 4:                  # LE Set Extended Advertising Data
            h, how, _frag, n = p[:4]
            chunk = bytes(p[4:4 + n])
            if how == 3:                                    # complete
                data[h], changed = chunk, h
            elif how == 1:
                parts[h] = chunk
            elif how in (0, 2):
                parts[h] = parts.get(h, b"") + chunk
                if how == 2:
                    data[h], changed = parts.pop(h), h
        elif op == 0x2039 and len(p) >= 2:                  # LE Set Extended Advertising Enable
            if p[1] == 0 and not p[0]:
                live.clear()
            for i in range(p[1]):
                h = p[2 + 4 * i] if 2 + 4 * i < len(p) else None
                was, live[h] = live.get(h), bool(p[0])
                if p[0] and not was and data.get(h):
                    yield t, data[h]
        elif op == 0xFD54 and p:                            # Android's older multi-advertising command
            if p[0] == 2 and len(p) >= 34:
                key = ("multi", p[33])
                data[key], changed = bytes(p[2:2 + min(p[1], 31)]), key
            elif p[0] == 5 and len(p) >= 3:
                key = ("multi", p[2])
                was, live[key] = live.get(key), bool(p[1])
                changed = key if p[1] and not was else None
        if changed is not None and live.get(changed) and data.get(changed):
            yield t, data[changed]


def fields(payload):
    out, i = [], 0
    while i < len(payload) and payload[i]:
        n = payload[i]
        out.append((payload[i + 1] if i + 1 < len(payload) else 0, payload[i + 2:i + 1 + n]))
        i += n + 1
    return out


# Records that make nearby phones show pairing pop-ups; a remote never needs them.
def _is_popup(payload):
    for kind, v in fields(payload):
        if kind == 0xFF and (v[:3] in (b"\x4c\x00\x07", b"\x4c\x00\x0f") or v[:3] == b"\x06\x00\x03"):
            return True
        if kind == 0x16 and v[:2] == b"\x2c\xfe":
            return True
    return False


def buttons(b, gap=0.8):
    """Group a log into button presses: [{'name', 'frames': [hex], 'times'}] plus notes for the user."""
    presses, last = [], None
    for t, payload in adverts(b):
        if _is_popup(payload):
            continue
        if last is None or t - last > gap:
            presses.append([])
        if not presses[-1] or presses[-1][-1] != payload:
            presses[-1].append(payload)
        last = t
    found = {}
    for p in presses:
        found.setdefault(tuple(p), 0)
        found[tuple(p)] += 1
    notes = []
    if not found:
        notes.append("No advertisements were found. Check that full Bluetooth logging was on before Bluetooth started.")
    elif len(presses) >= 4 and all(n == 1 for n in found.values()):
        notes.append("No two presses were the same. Either each button was pressed once, or the signal contains a "
                     "counter or changing code. A copied signal won't work in the second case.")
    if any(len(x) > 31 for p in found for x in p):
        notes.append("Some advertisements are longer than 31 bytes (extended advertising).")
    out = [{"name": f"Button {i}", "frames": [x.hex() for x in p], "seen": n}
           for i, (p, n) in enumerate(found.items(), 1)]
    return out, len(presses), notes


def read_log(path, out):
    items, presses, notes = buttons(Path(path).read_bytes())
    out = Path(out)
    if out.exists():
        raise ConvertError(f"{out} already exists. Choose another name so your edits aren't lost.")
    if items:
        out.write_text(json.dumps({"title": "Remote", "buttons": items}, indent=2), encoding="utf-8")
    return items, presses, notes
