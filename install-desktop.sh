#!/usr/bin/env bash
# install-desktop.sh — add zune manager to the GNOME app grid (your user only).
#   ./install-desktop.sh            install / update (sets up .venv if needed)
#   ./install-desktop.sh --remove   remove it again
set -euo pipefail
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
ID=io.github.mnavas.ZuneManager
APPS="$HOME/.local/share/applications"
ICONS="$HOME/.local/share/icons/hicolor/scalable/apps"

if [ "${1:-}" = "--remove" ]; then
    rm -f "$APPS/$ID.desktop" "$ICONS/$ID.svg"
    update-desktop-database -q "$APPS" 2>/dev/null || true
    echo "Removed."
    exit 0
fi

if ! "$HERE/.venv/bin/python" -c "import PySide6.QtWidgets, mutagen" >/dev/null 2>&1; then
    echo "Setting up the Python environment first…"
    "$HERE/setup-venv.sh"
fi

# Things the app needs that pip can't install: say so now, not mid-upload.
missing=()
command -v ffmpeg >/dev/null || missing+=("ffmpeg (sudo apt install ffmpeg)")
[ -x "${XUNE_BUILD:-$HOME/Code/XuneSyncLibrary/build}/upload_test_cli" ] || missing+=("the XuneSyncLibrary tools (see docs/installation.md)")
[ -f "$HOME/.mtpz-data" ] || missing+=("~/.mtpz-data, the Zune HD's MTPZ keys (see docs/installation.md)")

mkdir -p "$APPS" "$ICONS"
cp "$HERE/assets/$ID.svg" "$ICONS/$ID.svg"
cat > "$APPS/$ID.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=zune manager
GenericName=Music loader for Zune HD
Comment=Add albums to a Zune HD: look up tags and covers, convert to MP3, upload
Exec="$HERE/run.sh" %F
Path=$HERE
Icon=$ID
Terminal=false
Categories=AudioVideo;Audio;
Keywords=zune;music;mp3;flac;album;upload;
StartupNotify=true
StartupWMClass=$ID
DESKTOP
gtk-update-icon-cache -q -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
update-desktop-database -q "$APPS" 2>/dev/null || true
echo "Installed: look for “zune manager” in your apps."
if [ ${#missing[@]} -gt 0 ]; then
    echo
    echo "Still needed before it can send to the Zune:"
    for m in "${missing[@]}"; do echo "  - $m"; done
fi
