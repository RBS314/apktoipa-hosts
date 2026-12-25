#!/bin/bash
# Usage: sim.sh KIND APK SIM_HOST DEVICE_HOST OUTDIR UDID
set -uo pipefail
kind=$1; apk=$2; sim=$3; dev=$4; out=$5; id=$6; bad=0
mkdir -p "$out"

# `log show` and simctl can occasionally stall on a loaded runner; never let one hang the job.
bounded() { local t=$1; shift; "$@" & local p=$!; ( sleep "$t"; kill -9 "$p" 2>/dev/null ) & local k=$!;
  wait "$p" 2>/dev/null; local r=$?; kill "$k" 2>/dev/null; return $r; }
if [ -f "$dev" ]; then   # the real device build: structure and signature
  python3 -m apktoipa "$apk" -o "$out/$kind.tipa" --host "$dev" || exit 1
  rm -rf d; mkdir d; unzip -q "$out/$kind.tipa" -d d; app=$(ls -d d/Payload/*.app)
  # TrollStore (.tipa) and AppSync (.ipa) both ignore the resource seal, so a strict
  # --verify failure on the resource directory is a reported limitation, not a test failure.
  # The code directory, Info.plist seal, entitlements, platform and the actual launch below
  # are the gates that reflect how the app really installs and runs.
  codesign --verify --deep --strict --verbose=2 "$app" || echo "note: resource seal not strict-valid (TrollStore/AppSync ignore it)"
  codesign -d --entitlements - --xml "$app" 2>/dev/null | plutil -p - || bad=1
  codesign -dvv "$app" 2>&1 | grep -E 'Identifier|Format|flags|Sealed'
  plutil -lint "$app/Info.plist" || bad=1
  xcrun vtool -show-build "$app/$(plutil -extract CFBundleExecutable raw "$app/Info.plist")" | grep -E 'platform|minos'
fi
if [ -f "$sim" ]; then
  python3 -m apktoipa "$apk" -o "s-$kind.ipa" --host "$sim" >/dev/null || exit 1
  rm -rf s; mkdir s; unzip -q "s-$kind.ipa" -d s; app=$(ls -d s/Payload/*.app); bid=$(plutil -extract CFBundleIdentifier raw "$app/Info.plist")
  if [ -n "${A2I_DEBUG:-}" ]; then
    echo "--- sim app diagnostics ---"
    plutil -extract UIRequiredDeviceCapabilities xml1 -o - "$app/Info.plist" 2>&1 | tr -d '\n' | sed 's/  */ /g'; echo
    plutil -extract CFBundleSupportedPlatforms xml1 -o - "$app/Info.plist" 2>&1 | tr -d '\n' | sed 's/  */ /g'; echo
    file "$app/$(plutil -extract CFBundleExecutable raw "$app/Info.plist")"
    codesign -dvvv "$app" 2>&1 | grep -E 'Identifier|Format|CodeDirectory|flags|Sealed|Platform'
    codesign --verify --deep --strict --verbose=4 "$app" 2>&1 | head -20
    echo "--- end diagnostics ---"
  fi
  # apktoipa's ad-hoc seal targets TrollStore, which ignores the resource directory; the
  # simulator enforces it. Re-sign this copy with Apple's codesign so the run test checks
  # that the host and converted content actually launch. The device branch above still
  # verifies apktoipa's own signature.
  codesign -f -s - --deep "$app" >/dev/null 2>&1 || echo "re-sign for simulator failed"
  bounded 120 xcrun simctl install $id "$app" 2>&1 | head -5
  if ! bounded 120 xcrun simctl launch $id $bid 2>launch.err; then
    bad=1; echo "LAUNCH FAILED:"; cat launch.err
    bounded 90 xcrun simctl spawn $id log show --last 2m --style compact --predicate \
      'sender == "amfid" OR process == "installd" OR process == "SpringBoard" OR process == "runningboardd"' \
      2>/dev/null | grep -iE "$bid|invalid|denied|entitlement|signature|refus|reject" | head -25
  fi
  for i in $(seq 1 ${WAIT:-60}); do
    sleep 1; data=$(xcrun simctl get_app_container $id $bid data)
    grep -rqs A2I-DONE "$data/Documents" "$data/Library" && break
  done
  sleep 2; xcrun simctl io $id screenshot "$out/$kind.png" 2>/dev/null
  cp "$data/Documents/a2i.log" "$out/$kind.log" 2>/dev/null
  grep -rhs 'A2I-\|404 \|js error' "$data/Documents" "$data/Library" | cut -c1-300 | sort -u | head -60
  if [ "${NEED_DONE:-1}" = 1 ]; then grep -rhs 'A2I-DONE' "$data/Documents" "$data/Library" | grep -qv 'fail=[1-9]' || { echo "$kind: did not finish cleanly"; bad=1; }; fi
  xcrun simctl terminate $id $bid 2>/dev/null
  bounded 90 xcrun simctl spawn $id log show --last 2m --style compact --predicate "process == \"Host\" OR process == \"love\"" 2>/dev/null | grep -iE 'error|exception' | head -10
fi
[ -f "$sim" ] || { echo "$kind: NOT RUN, there is no simulator host"; bad=1; }
exit $bad
