#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

: "${GITHUB_TOKEN:?Set GITHUB_TOKEN with repo scope}"
REPO="${GITHUB_REPO:-varmavikas798-code/ResQMesh}"
GRADLE="${GRADLE:-$HOME/.gradle/wrapper/dists/gradle-8.10.2-bin/a04bxjujx95o3nb99gddekhwo/gradle-8.10.2/bin/gradle}"

CODE=$(sed -n 's/^VERSION_CODE=//p' android/version.properties)
NEXT=$((CODE + 1))
NAME="${1:-1.$NEXT}"

sed -i '' "s/^VERSION_CODE=.*/VERSION_CODE=$NEXT/" android/version.properties
sed -i '' "s/^VERSION_NAME=.*/VERSION_NAME=$NAME/" android/version.properties

cd android
"$GRADLE" assembleDebug
APK="$ROOT/android/app/build/outputs/apk/debug/app-debug.apk"
cd "$ROOT"

cp "$APK" "$HOME/Downloads/ResQNet.apk"

RESP=$(curl -sf -X POST \
  -H "Authorization: token $GITHUB_TOKEN" \
  -H "Accept: application/vnd.github+json" \
  "https://api.github.com/repos/$REPO/releases" \
  -d "{\"tag_name\":\"v$NEXT\",\"name\":\"ResQNet v$NAME\",\"body\":\"Automatic update build $NEXT\"}")

UPLOAD=$(printf '%s' "$RESP" | python3 -c 'import sys,json;print(json.load(sys.stdin)["upload_url"].split("{")[0])')

curl -sf -X POST \
  -H "Authorization: token $GITHUB_TOKEN" \
  -H "Content-Type: application/vnd.android.package-archive" \
  --data-binary @"$APK" \
  "$UPLOAD?name=ResQNet.apk" >/dev/null

echo "Released v$NEXT ($NAME)"
