#!/usr/bin/env bash
# Startet das Schnittpult. Optional: anderer Projektordner als erstes Argument.
cd "$(dirname "$0")"
STANDARD=projekt; [ -d projekt ] || STANDARD=beispielprojekt
exec python3 schnittpult/server.py "${1:-$STANDARD}" "${@:2}"
