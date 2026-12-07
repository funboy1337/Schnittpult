#!/usr/bin/env bash
# Entfernt das Schnittpult wieder. Projekte, Skripte und Videos bleiben unangetastet.
DATEN="${XDG_DATA_HOME:-$HOME/.local/share}"
rm -rf "$DATEN/schnittpult/programm" "$DATEN/schnittpult/updates" "$DATEN/schnittpult/instanzen"
rm -f "$HOME/.local/bin/schnittpult" "$DATEN/applications/schnittpult.desktop" "$DATEN/icons/hicolor/scalable/apps/schnittpult.svg"
command -v update-desktop-database >/dev/null && update-desktop-database "$DATEN/applications" 2>/dev/null || true
MELDUNG="Schnittpult wurde entfernt. Projekte, Videos und Einstellungen (~/.config/schnittpult) bleiben erhalten."
echo "$MELDUNG"
if [ ! -t 1 ]; then
  command -v kdialog >/dev/null && kdialog --title Schnittpult --msgbox "$MELDUNG" 2>/dev/null \
    || { command -v notify-send >/dev/null && notify-send Schnittpult "$MELDUNG"; } || true
fi
