#!/bin/bash
# Usage: build.sh VERSION OUTDIR   (run in an empty folder)
# Exports an empty project with the official Godot editor, then compiles it unsigned.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); v=$1; out=$2; major=${v%%.*}
base="https://github.com/godotengine/godot/releases/download/$v-stable"
if [ "$major" = 3 ]; then mac="Godot_v$v-stable_osx.universal.zip"; tdir="$HOME/Library/Application Support/Godot/templates"
else mac="Godot_v$v-stable_macos.universal.zip"; tdir="$HOME/Library/Application Support/Godot/export_templates"; fi
curl -fsSL "$base/$mac" -o ed.zip & a=$!
curl -fsSL "$base/Godot_v$v-stable_export_templates.tpz" -o t.zip & b=$!
wait $a; wait $b
unzip -q ed.zip; mkdir -p "$tdir/$v.stable"
# Godot 3 names the iOS template iphone.zip
unzip -qj t.zip 'templates/ios.zip' 'templates/iphone.zip' 'templates/version.txt' -d "$tdir/$v.stable" || [ $? = 11 ]
rm t.zip; ls -la "$tdir/$v.stable"
godot=$(ls -d "$PWD"/Godot*.app)/Contents/MacOS/Godot
mkdir -p proj xc; cp "$here/icon.png" proj/icon.png
if [ "$major" = 3 ]; then
cat > proj/project.godot <<P
config_version=4
[application]
config/name="Host"
config/icon="res://icon.png"
run/main_scene="res://main.tscn"
[rendering]
vram_compression/import_etc=true
vram_compression/import_etc2=true
vram_compression/import_pvrtc=true
quality/driver/driver_name="GLES2"
P
printf '[gd_scene format=2]\n[node name="Main" type="Node"]\n' > proj/main.tscn
else
cat > proj/project.godot <<P
config_version=5
[application]
config/name="Host"
config/icon="res://icon.png"
run/main_scene="res://main.tscn"
[rendering]
textures/vram_compression/import_etc2_astc=true
P
printf '[gd_scene format=3]\n[node name="Main" type="Node"]\n' > proj/main.tscn
fi
cat > proj/export_presets.cfg <<P
[preset.0]
name="iOS"
platform="iOS"
runnable=true
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path=""
[preset.0.options]
application/app_store_team_id="AAAAAAAAAA"
application/bundle_identifier="com.apktoipa.host"
application/identifier="com.apktoipa.host"
application/short_version="1.0"
application/version="1.0"
application/export_project_only=true
application/min_ios_version="15.0"
architectures/arm64=true
P
if [ "$major" = 3 ]; then
  "$godot" --no-window --path proj --export iOS "$PWD/xc/Host.ipa" || true
else
  "$godot" --headless --path proj --import || true
  "$godot" --headless --path proj --export-release iOS "$PWD/xc/Host.ipa" || true
fi
ls xc; test -d xc/Host.xcodeproj
mkdir -p "$out"
for sdk in iphoneos iphonesimulator; do
  extra=""; arch=arm64
  if [ $sdk = iphonesimulator ]; then
    extra="-sim"; arch=$(uname -m)
    # Godot 3 ships an Intel-only simulator library; it runs under Rosetta.
    if [ "$major" = 3 ]; then arch=x86_64; fi
  fi
  if xcodebuild -project xc/Host.xcodeproj -target Host -configuration Release -sdk $sdk -arch $arch ONLY_ACTIVE_ARCH=NO \
      IPHONEOS_DEPLOYMENT_TARGET=15.0 CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY="" \
      SYMROOT="$PWD/build" -quiet > $sdk.log 2>&1; then
    (cd build/Release-$sdk && strip -x Host.app/Host 2>/dev/null || true; zip -qry "$out/godot-$v$extra.zip" Host.app)
  else
    grep -E 'error:|Undefined|ld:' $sdk.log | head -30 || tail -30 $sdk.log
    [ $sdk = iphonesimulator ] || exit 1
    echo "::warning::no simulator build for Godot $v"
  fi
done
