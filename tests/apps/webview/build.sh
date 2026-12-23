set -euo pipefail
# A hand-written WebView Activity, built with the bare SDK tools.
bt=$(ls -d $ANDROID_HOME/build-tools/* | sort -V | tail -1); jar=$(ls -d $ANDROID_HOME/platforms/android-*/android.jar | sort -V | tail -1)
mkdir -p a/game/data res/drawable-xxhdpi o; cp ../../harness.js a/game/; cp ../../info.json a/game/data/; cp ../../../../ios/godot/icon.png a/game/data/pic.png; cp ../../../../ios/godot/icon.png res/drawable-xxhdpi/ic.png
echo '<!DOCTYPE html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><body style="background:#fff;font:13px monospace"><h3>WebView test</h3><div id=out></div><script src="file:///android_asset/game/harness.js"></script><script>window.ASSET="file:///android_asset/game/";runChecks("webview",webChecks)</script>' > a/game/index.html
cat > AndroidManifest.xml <<M
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.example.webview" android:versionCode="3" android:versionName="1.2-beta">
<application android:label="WebView Tést" android:icon="@drawable/ic"><activity android:name=".M" android:exported="true" android:screenOrientation="portrait"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity></application></manifest>
M
printf 'package com.example.webview;public class M extends android.app.Activity{protected void onCreate(android.os.Bundle b){super.onCreate(b);android.webkit.WebView w=new android.webkit.WebView(this);setContentView(w);w.loadUrl("file:///android_asset/game/index.html");}}' > M.java
$bt/aapt2 compile --dir res -o r.zip; $bt/aapt2 link -o "$OUT" -I $jar --manifest AndroidManifest.xml -A a --min-sdk-version 24 --target-sdk-version 34 r.zip
javac -source 8 -target 8 -cp $jar -d o M.java 2>/dev/null; $bt/d8 --min-api 24 --lib $jar --output . $(find o -name '*.class'); zip -q "$OUT" classes.dex
