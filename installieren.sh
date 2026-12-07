#!/usr/bin/env bash
# Doppelklick oder im Terminal:  ./installieren.sh
# Baut das Programmpaket und installiert es für dich ins Anwendungsmenü.
set -euo pipefail
cd "$(dirname "$0")"
bash werkzeuge/build.sh
VERSION=$(ls -d dist/Schnittpult-*/ | sort -V | tail -1)
bash "$VERSION/installieren.sh"
