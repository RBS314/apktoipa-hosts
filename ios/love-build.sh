#!/bin/bash
# Usage: love-build.sh iphoneos|iphonesimulator output.zip   (run in an empty folder)
set -euo pipefail
sdk=$1; out=$2; v=11.5; arch=arm64
if [ "$sdk" = iphonesimulator ]; then arch=$(uname -m); fi
curl -fsSLO "https://github.com/love2d/love/releases/download/$v/love-$v-ios-source.zip"
curl -fsSLO "https://github.com/love2d/love/releases/download/$v/love-$v-apple-libraries.zip"
unzip -q "love-$v-ios-source.zip" -d src; unzip -q "love-$v-apple-libraries.zip" -d libs
rm -rf src/__MACOSX libs/__MACOSX
proj=$(find src -name love.xcodeproj | head -1); dir=$(dirname "$proj")
if [ ! -d "$dir/ios/libraries" ]; then cp -R "$(find libs -type d -path '*iOS/libraries' | head -1)" "$dir/ios/libraries"; fi
xcodebuild -project "$proj" -target love-ios -configuration Release -sdk "$sdk" -arch $arch ONLY_ACTIVE_ARCH=NO \
  IPHONEOS_DEPLOYMENT_TARGET=15.0 CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO SYMROOT="$PWD/build" -quiet
app=$(find build -maxdepth 2 -name '*.app' | head -1)
(cd "$(dirname "$app")" && zip -qry "$out" "$(basename "$app")")
