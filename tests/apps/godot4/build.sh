set -euo pipefail
v=${GV:-4.5.1}; major=${v%%.*}; b="https://github.com/godotengine/godot/releases/download/$v-stable"
if [ $major = 3 ]; then ed="Godot_v$v-stable_linux_headless.64"; else ed="Godot_v$v-stable_linux.x86_64"; fi
curl -fsSL "$b/$ed.zip" -o e.zip & a=$!; curl -fsSL "$b/Godot_v$v-stable_export_templates.tpz" -o t.zip & c=$!; wait $a; wait $c
unzip -q e.zip
if [ $major = 3 ]; then t=~/.local/share/godot/templates/$v.stable; cfg=~/.config/godot; else t=~/.local/share/godot/export_templates/$v.stable; cfg=~/.config/godot; fi
mkdir -p $t $cfg p; unzip -qj t.zip 'templates/android_*' templates/version.txt -d $t; rm t.zip
keytool -genkeypair -keystore debug.keystore -storepass android -alias androiddebugkey -keypass android -dname CN=a -keyalg RSA -validity 999 2>/dev/null
cp ../../godot$major/main.gd p/; cp ../../../../ios/godot/icon.png p/
sc=$([ $major = 3 ] && echo 2 || echo 3)
printf '[gd_scene load_steps=2 format=%s]\n[ext_resource path="res://main.gd" type="Script" id=%s]\n[node name="Main" type="Node2D"]\nscript = ExtResource(%s)\n' $sc $([ $major = 3 ] && echo '1' || echo '"1"') $([ $major = 3 ] && echo ' 1 ' || echo '"1"') > p/main.tscn
if [ $major = 3 ]; then
printf 'config_version=4\n[application]\nconfig/name="Godot3 Test"\nrun/main_scene="res://main.tscn"\nconfig/icon="res://icon.png"\n[rendering]\nquality/driver/driver_name="GLES2"\nvram_compression/import_etc=true\n' > p/project.godot
printf '[gd_resource type="EditorSettings" format=2]\n[resource]\nexport/android/android_sdk_path = "%s"\nexport/android/debug_keystore = "%s/debug.keystore"\nexport/android/debug_keystore_user = "androiddebugkey"\nexport/android/debug_keystore_pass = "android"\n' "$ANDROID_HOME" "$PWD" > $cfg/editor_settings-3.tres
else
printf 'config_version=5\n[application]\nconfig/name="Godot4 Test"\nrun/main_scene="res://main.tscn"\nconfig/icon="res://icon.png"\n[rendering]\nrenderer/rendering_method="gl_compatibility"\nrenderer/rendering_method.mobile="gl_compatibility"\ntextures/vram_compression/import_etc2_astc=true\n' > p/project.godot
printf '[gd_resource type="EditorSettings" format=3]\n[resource]\nexport/android/android_sdk_path = "%s"\nexport/android/java_sdk_path = "%s"\nexport/android/debug_keystore = "%s/debug.keystore"\nexport/android/debug_keystore_user = "androiddebugkey"\nexport/android/debug_keystore_pass = "android"\n' "$ANDROID_HOME" "$JAVA_HOME" "$PWD" > $cfg/editor_settings-${v%.*}.tres
cp $cfg/editor_settings-${v%.*}.tres $cfg/editor_settings-4.tres
fi
cat > p/export_presets.cfg <<P
[preset.0]
name="Android"
platform="Android"
runnable=true
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path=""
[preset.0.options]
architectures/arm64-v8a=true
architectures/armeabi-v7a=false
package/unique_name="com.example.godot${major}test"
package/name="Godot${major} Test"
P
if [ $major = 3 ]; then ./$ed --path p --export-debug Android "$OUT"; else ./$ed --headless --path p --import || true; ./$ed --headless --path p --export-debug Android "$OUT"; fi
