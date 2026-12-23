#!/bin/bash
# Usage: build.sh iphoneos|iphonesimulator output.zip
set -euo pipefail
cd "$(dirname "$0")"
sdk=$1; out=$2; app=$(mktemp -d)/Host.app; mkdir -p "$app"
if [ "$sdk" = iphoneos ]; then target=arm64-apple-ios15.0; else target=$(uname -m)-apple-ios15.0-simulator; fi
xcrun -sdk "$sdk" clang -target "$target" -fobjc-arc -Os -Wall -Wno-arc-performSelector-leaks -Wno-deprecated-declarations \
  main.m -o "$app/Host" -framework Foundation -framework CoreGraphics -framework UIKit -framework WebKit -framework AVFoundation -framework AudioToolbox -framework Network -lsqlite3
cp shim.js Info.plist "$app/"
printf 'APPL????' > "$app/PkgInfo"
if [ "$sdk" = iphoneos ]; then
  /usr/libexec/PlistBuddy -c 'Add :CFBundleSupportedPlatforms array' -c 'Add :CFBundleSupportedPlatforms:0 string iPhoneOS' "$app/Info.plist"
else
  /usr/libexec/PlistBuddy -c 'Add :CFBundleSupportedPlatforms array' -c 'Add :CFBundleSupportedPlatforms:0 string iPhoneSimulator' "$app/Info.plist"
fi
(cd "$(dirname "$app")" && zip -qry "$out" Host.app)
