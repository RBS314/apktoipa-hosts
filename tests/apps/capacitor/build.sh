set -euo pipefail
mkdir app; cd app; npm init -y >/dev/null
npm i @capacitor/core@7 @capacitor/android@7 @capacitor/cli@7 @capacitor/{app,preferences,filesystem,device,network,status-bar}@7 esbuild >/dev/null 2>&1
mkdir -p www/data; cp ../../../harness.js www/; cp ../../../info.json www/data/; cp ../../../../../ios/godot/icon.png www/data/pic.png
cp ../../main.js .; npx esbuild main.js --bundle --outfile=www/main.js
echo '<!DOCTYPE html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><body style="background:#fff;font:13px monospace"><h3>Capacitor test</h3><div id=out></div><script src=harness.js></script><script src=main.js></script>' > www/index.html
npx cap init "Capacitor Test" com.example.captest --web-dir www >/dev/null; npx cap add android >/dev/null
(cd android && ./gradlew -q assembleDebug)
cp "$(find android -name '*-debug.apk' | head -1)" "$OUT"
