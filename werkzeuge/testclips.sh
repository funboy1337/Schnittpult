#!/usr/bin/env bash
# Erzeugt Testclips (Farbbalken, Testbild, Testtöne) für das Beispielprojekt.
# Braucht ffmpeg. Aufruf:  bash werkzeuge/testclips.sh
set -euo pipefail
cd "$(dirname "$0")/../beispielprojekt/material"
mkdir -p roh/tag1 roh/tag2 bearbeitet fremd
command -v ffmpeg >/dev/null || { echo "ffmpeg fehlt – bitte installieren (sudo pacman -S ffmpeg)"; exit 1; }
clip() { # ziel quelle dauer frequenz text
  ffmpeg -v error -y -f lavfi -i "$2=size=1280x720:rate=25:duration=$3" \
    -f lavfi -i "sine=frequency=$4:duration=$3" \
    -vf "drawtext=text='$5':fontcolor=white:fontsize=44:box=1:boxcolor=black@0.6:boxborderw=12:x=(w-text_w)/2:y=h-120,drawtext=text='%{pts\:hms}':fontcolor=yellow:fontsize=36:box=1:boxcolor=black@0.6:x=30:y=30" \
    -c:v libx264 -pix_fmt yuv420p -preset veryfast -crf 28 -c:a aac -b:a 96k -movflags +faststart -map_metadata -1 -fflags +bitexact -shortest "$1"
  echo "  $1"
}
clip roh/tag1/S01_zutaten_take1.mp4   smptebars 12 440 "S01 Zutaten - Take 1"
clip roh/tag1/S01_zutaten_take2.mp4   smptehdbars 10 523 "S01 Zutaten - Take 2"
clip roh/tag1/S02_waage_nah.mp4       testsrc2 15 330 "S02 Waage nah"
clip roh/tag2/S04_kneten.mp4          testsrc 14 392 "S04 Kneten"
clip roh/tag2/kamera_0007.mp4         rgbtestsrc 8 660 "Kamera 0007 (noch nicht zugeordnet)"
clip roh/tag2/S06_ofen.mp4            smptebars 11 294 "S06 Ofen"
clip bearbeitet/S01_zutaten_v1.mp4    testsrc2 9 440 "S01 Schnitt v1"
clip bearbeitet/S01_zutaten_v2.mp4    smptehdbars 9 494 "S01 Schnitt v2"
clip bearbeitet/S02_waage_v1.mp4      testsrc 12 349 "S02 Schnitt v1"
ffmpeg -v error -y -f lavfi -i "sine=frequency=220:duration=20" -af "volume=0.4" -c:a libmp3lame -q:a 6 \
  -map_metadata -1 -fflags +bitexact fremd/platzhalter_musik.mp3
echo "  fremd/platzhalter_musik.mp3"
echo "Fertig."
