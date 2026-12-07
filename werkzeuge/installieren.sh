#!/usr/bin/env bash
# Installiert das Schnittpult für den aktuellen Benutzer (ohne Administratorrechte) nach ~/.local.
# Auch der Updater ruft dieses Skript auf (SCHNITTPULT_STILL=1: keine Fenster).
# Optional: Projektordner als Argument – der erscheint dann gleich unter „Zuletzt geöffnet“.
set -euo pipefail
QUELLE="$(cd "$(dirname "$0")" && pwd)/programm"
DATEN="${XDG_DATA_HOME:-$HOME/.local/share}"
APP="$DATEN/schnittpult/programm"
mkdir -p "$APP" "$HOME/.local/bin" "$DATEN/applications" "$DATEN/icons/hicolor/scalable/apps"
# Erst vollständig daneben aufbauen und prüfen, dann austauschen: Scheitert etwas, bleibt die alte Version startbar.
rm -rf "$APP.neu"
trap 'rm -rf "$APP.neu"; if [ ! -e "$APP" ] && [ -e "$APP.alt" ]; then mv "$APP.alt" "$APP"; fi' EXIT
cp -r "$QUELLE" "$APP.neu"
[ -x "$APP.neu/schnittpult-start" ]
[ -f "$APP.neu/static/index.html" ]
PYTHONDONTWRITEBYTECODE=1 python3 - "$APP.neu" <<'PY'
import sys
from pathlib import Path
dateien = list(Path(sys.argv[1]).glob("*.py"))
assert any(d.name == "app.py" for d in dateien)
for d in dateien:
    compile(d.read_bytes(), str(d), "exec")
PY
if [ -e "$APP" ]; then rm -rf "$APP.alt"; mv "$APP" "$APP.alt"; fi
mv "$APP.neu" "$APP"
rm -rf "$APP.alt"
ln -sf "$APP/schnittpult-start" "$HOME/.local/bin/schnittpult"
cp "$APP/schnittpult.svg" "$DATEN/icons/hicolor/scalable/apps/schnittpult.svg"
cat > "$DATEN/applications/schnittpult.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Version=1.0
Name=Schnittpult
GenericName=Skript- und Materialverwaltung für Filme
Comment=Drehbuch und Filmmaterial nebeneinander
Exec="$APP/schnittpult-start" %f
Icon=schnittpult
Terminal=false
Categories=AudioVideo;Video;
Keywords=Film;Skript;Drehbuch;Schnitt;Doku;
StartupNotify=true
StartupWMClass=schnittpult
DESKTOP
command -v update-desktop-database >/dev/null && update-desktop-database "$DATEN/applications" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$DATEN/icons/hicolor" 2>/dev/null || true
# Projekt vormerken (nur wenn ausdrücklich angegeben)
PROJEKT="${1:-}"
if [ -n "$PROJEKT" ] && [ -d "$PROJEKT" ]; then
  PROJEKT="$(cd "$PROJEKT" && pwd)"
  python3 - "$PROJEKT" <<'PY'
import json, os, sys
from pathlib import Path
k = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "schnittpult" / "einstellungen.json"
k.parent.mkdir(parents=True, exist_ok=True)
e = json.loads(k.read_text("utf-8")) if k.exists() else {}
z = [p for p in e.get("zuletzt", []) if p != sys.argv[1]]
e["zuletzt"] = [sys.argv[1]] + z
k.write_text(json.dumps(e, ensure_ascii=False, indent=2), "utf-8")
PY
fi
MELDUNG="Schnittpult ist installiert. Du findest es im Anwendungsmenü unter „Schnittpult“ (Multimedia)."
python3 -c "import PySide6.QtWebEngineWidgets" 2>/dev/null || MELDUNG="$MELDUNG

Achtung: Es fehlt noch Qt WebEngine. Bitte einmal im Terminal ausführen:
sudo pacman -S pyside6 qt6-webengine ffmpeg"
echo "$MELDUNG"
if [ ! -t 1 ] && [ -z "${SCHNITTPULT_STILL:-}" ]; then
  command -v kdialog >/dev/null && kdialog --title Schnittpult --msgbox "$MELDUNG" || \
  { command -v zenity >/dev/null && zenity --info --title=Schnittpult --text="$MELDUNG"; } || true
fi
