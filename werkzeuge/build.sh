#!/usr/bin/env bash
# Baut das auslieferbare Paket:  dist/Schnittpult-<Version>/  und  dist/Schnittpult-<Version>-linux.tar.gz
# Darin: das Programm, Startdatei, .desktop-Eintrag, Symbol, installieren.sh / deinstallieren.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(python3 -c "import re;print(re.search(r'VERSION = \"(.+?)\"', open('schnittpult/app.py').read()).group(1))")
ZIEL="dist/Schnittpult-$VERSION"
rm -rf "$ZIEL" && mkdir -p "$ZIEL/programm/static"
cp schnittpult/{app.py,abgleich.py,aktualisierung.py,mischen.py,plattform.py,server.py,schnitt.py,selbsttest.py,schnittpult.svg,schnittpult-start} "$ZIEL/programm/"
cp schnittpult/static/* "$ZIEL/programm/static/"
mkdir "$ZIEL/programm/beispielprojekt"
cp -r beispielprojekt/{projekt.json,skript,szenen,material} "$ZIEL/programm/beispielprojekt/"
cp README.md werkzeuge/deinstallieren.sh "$ZIEL/programm/"
cp werkzeuge/installieren.sh werkzeuge/deinstallieren.sh "$ZIEL/"
chmod +x "$ZIEL"/*.sh "$ZIEL/programm/deinstallieren.sh" "$ZIEL/programm/schnittpult-start" "$ZIEL/programm/app.py"
python3 -m py_compile "$ZIEL"/programm/*.py && rm -rf "$ZIEL/programm/__pycache__"
# Ohne Benutzernamen und Uhrzeiten des Rechners, auf dem gebaut wird
tar -C dist --sort=name --owner=0 --group=0 --numeric-owner --mtime="@0" -cf - "Schnittpult-$VERSION" \
  | gzip -n > "dist/Schnittpult-$VERSION-linux.tar.gz"
echo "Fertig: $ZIEL  und  dist/Schnittpult-$VERSION-linux.tar.gz"
