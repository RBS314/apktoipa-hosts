set -euo pipefail
# LÖVE's own "embed" recipe: put game.love into the official APK.
curl -fsSL https://github.com/love2d/love/releases/download/11.5/love-11.5-android.apk -o "$OUT"
mkdir assets; (cd ../ && zip -q work/assets/game.love main.lua)
zip -q "$OUT" assets/game.love
