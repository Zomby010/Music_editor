#!/usr/bin/env bash
# Wrap the PyInstaller folder (dist/MusicEditor) into an AppImage.
# Usage: packaging/linux/build_appimage.sh <version>
set -euo pipefail
VERSION="${1:-0.0.0}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DIST="$ROOT/dist"
APPDIR="$ROOT/packaging/build/AppDir"
TOOL="$ROOT/packaging/build/appimagetool-x86_64.AppImage"

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib" "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/256x256/apps"
cp -a "$DIST/MusicEditor" "$APPDIR/usr/lib/music-editor"
cp "$ROOT/packaging/linux/music-editor.desktop" "$APPDIR/music-editor.desktop"
cp "$ROOT/packaging/linux/music-editor.desktop" "$APPDIR/usr/share/applications/"
cp "$ROOT/packaging/build/icon.png" "$APPDIR/music-editor.png"
cp "$ROOT/packaging/build/icon.png" "$APPDIR/usr/share/icons/hicolor/256x256/apps/music-editor.png"
cat > "$APPDIR/AppRun" <<'RUN'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/lib/music-editor/music-editor" "$@"
RUN
chmod +x "$APPDIR/AppRun"

if [ ! -x "$TOOL" ]; then
  curl -fsSL -o "$TOOL" \
    https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$TOOL"
fi
# Extract-and-run works where FUSE isn't available (CI runners, containers).
APPIMAGE_EXTRACT_AND_RUN=1 ARCH=x86_64 "$TOOL" --no-appstream "$APPDIR" "$DIST/MusicEditor-$VERSION-linux-x86_64.AppImage"
echo "Built $DIST/MusicEditor-$VERSION-linux-x86_64.AppImage"
