#!/bin/bash
# İmzala (sertifika varsa), Apple'a onaylat, .dmg ve güncelleme zip'i üret.
set -euo pipefail
ARCH=$(uname -m)
if [ -n "${MAC_CERT_P12:-}" ]; then
  KC="$RUNNER_TEMP/pogo.keychain-db"; PW=$(uuidgen)
  security create-keychain -p "$PW" "$KC"
  security set-keychain-settings -lut 3600 "$KC"
  security unlock-keychain -p "$PW" "$KC"
  echo "$MAC_CERT_P12" | base64 --decode > "$RUNNER_TEMP/cert.p12"
  security import "$RUNNER_TEMP/cert.p12" -k "$KC" -P "$MAC_CERT_PASSWORD" -T /usr/bin/codesign
  rm "$RUNNER_TEMP/cert.p12"
  security set-key-partition-list -S apple-tool:,apple: -s -k "$PW" "$KC" >/dev/null
  security list-keychains -d user -s "$KC" login.keychain-db
  CODESIGN_ID=$(security find-identity -v -p codesigning "$KC" \
    | awk '/Developer ID Application/ {print $2; exit}')
  [ -n "$CODESIGN_ID" ] || { echo "Developer ID Application sertifikası yok"; exit 1; }
  export CODESIGN_ID
fi
python -m PyInstaller --noconfirm pogo.spec
mkdir -p out dmg
notarize() {
  xcrun notarytool submit "$1" --wait --apple-id "$APPLE_ID" \
    --password "$APPLE_APP_PASSWORD" --team-id "$APPLE_TEAM_ID"
}
if [ -n "${CODESIGN_ID:-}" ]; then
  ditto -c -k --keepParent dist/Pogo.app notarize.zip
  notarize notarize.zip
  xcrun stapler staple dist/Pogo.app
fi
codesign --verify --deep --strict dist/Pogo.app
ditto -c -k --keepParent dist/Pogo.app "out/Pogo-mac-$ARCH.zip"
ditto dist/Pogo.app dmg/Pogo.app
ln -s /Applications dmg/Applications
DMG="out/Pogo-mac-$ARCH.dmg"
hdiutil create -volname "Pogo" -srcfolder dmg -ov -format UDZO "$DMG"
if [ -n "${CODESIGN_ID:-}" ]; then
  codesign --sign "$CODESIGN_ID" --timestamp "$DMG"
  notarize "$DMG"
  xcrun stapler staple "$DMG"
fi
