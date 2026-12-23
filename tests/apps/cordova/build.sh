set -euo pipefail
npm i -g cordova@12 >/dev/null 2>&1
cordova telemetry off >/dev/null || true
cordova create app com.example.cordova_test "Cordova Test" >/dev/null; cd app
cp ../../index.html ../../../harness.js www/; mkdir -p www/data; cp ../../../info.json www/data/; cp www/img/logo.png www/data/pic.png
cordova platform add android >/dev/null
for p in device file network-information statusbar dialogs vibration; do cordova plugin add cordova-plugin-$p >/dev/null; done
cordova plugin add cordova-sqlite-storage >/dev/null
cordova build android --debug -- --packageType=apk | tail -3
cp "$(find . -name '*.apk' | head -1)" "$OUT"
