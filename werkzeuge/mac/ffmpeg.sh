#!/usr/bin/env bash
# Baut ffmpeg und ffprobe für den Mac aus den Quellen, nur unter LGPL (kein --enable-gpl, nichts „nonfree“).
# libvpx (WebM-Vorschau) und opus (Ton der Vorschau) werden fest eingebunden, beide BSD-Lizenz.
# Ergebnis: schnittpult/ffmpeg/{ffmpeg,ffprobe,LICENSE.txt}. Läuft nur auf macOS, normalerweise auf GitHub.
set -euo pipefail
cd "$(dirname "$0")/../.."
[ "$(uname)" = Darwin ] || { echo "Nur auf macOS."; exit 1; }

FFMPEG=ffmpeg-9.1;  FFMPEG_URL=https://ffmpeg.org/releases/$FFMPEG.tar.xz
FFMPEG_SHA=1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433  # Signatur des FFmpeg-Projekts geprüft
VPX=libvpx-1.17.0;  VPX_URL=https://github.com/webmproject/libvpx/archive/refs/tags/v1.17.0.tar.gz
VPX_SHA=1020f184046187baa2985dbde38e0691f49c44088bca7a1842b0236c6081dc0a
OPUS=opus-1.6.1;    OPUS_URL=https://downloads.xiph.org/releases/opus/$OPUS.tar.gz
OPUS_SHA=6ffcb593207be92584df15b32466ed64bbec99109f007c82205f0194572411a1  # wie in SHA256SUMS.txt von xiph.org

export MACOSX_DEPLOYMENT_TARGET=14.0
BAU="$PWD/build/ffmpeg-mac"; PREFIX="$BAU/prefix"; ZIEL="$PWD/schnittpult/ffmpeg"
mkdir -p "$BAU/quellen"
export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig"
export CFLAGS="-mmacosx-version-min=14.0" LDFLAGS="-mmacosx-version-min=14.0"
JOBS=$(sysctl -n hw.ncpu)

holen() {  # url sha datei
  local d="$BAU/quellen/$3"
  if [ ! -f "$d" ] || ! echo "$2  $d" | shasum -a 256 -c - >/dev/null 2>&1; then
    curl -fsSL --retry 3 -o "$d" "$1"
  fi
  echo "$2  $d" | shasum -a 256 -c -
}
holen "$FFMPEG_URL" "$FFMPEG_SHA" "$FFMPEG.tar.xz"
holen "$VPX_URL" "$VPX_SHA" "$VPX.tar.gz"
holen "$OPUS_URL" "$OPUS_SHA" "$OPUS.tar.gz"

rm -rf "$BAU/src" "$PREFIX" && mkdir -p "$BAU/src" "$PREFIX"
cd "$BAU/src"
tar xf "$BAU/quellen/$OPUS.tar.gz"
(cd "$OPUS" && ./configure --prefix="$PREFIX" --disable-shared --enable-static --disable-doc --disable-extra-programs \
   && make -j"$JOBS" && make install)

tar xf "$BAU/quellen/$VPX.tar.gz"
(cd "$VPX" && ./configure --prefix="$PREFIX" --disable-shared --enable-static --disable-examples --disable-tools \
   --disable-docs --disable-unit-tests --enable-vp8 --enable-vp9 --enable-pic \
   --extra-cflags="-mmacosx-version-min=14.0" && make -j"$JOBS" && make install)

tar xf "$BAU/quellen/$FFMPEG.tar.xz"
cd "$FFMPEG"
./configure --prefix="$PREFIX" --disable-autodetect --enable-zlib --enable-videotoolbox --enable-audiotoolbox \
  --enable-libvpx --enable-libopus --disable-shared --enable-static --disable-doc --disable-ffplay --disable-debug \
  --pkg-config-flags=--static --extra-cflags="-I$PREFIX/include -mmacosx-version-min=14.0" \
  --extra-ldflags="-L$PREFIX/lib -mmacosx-version-min=14.0"
make -j"$JOBS"

rm -rf "$ZIEL" && mkdir -p "$ZIEL"
cp ffmpeg ffprobe "$ZIEL/"
cp COPYING.LGPLv2.1 "$ZIEL/LICENSE.txt"
{ echo; echo "=== libvpx ($VPX) ==="; cat "../$VPX/LICENSE"; echo; echo "=== opus ($OPUS) ==="; cat "../$OPUS/COPYING"; } >> "$ZIEL/LICENSE.txt"

# Prüfen: LGPL, beide Encoder da, keine fremden Bibliotheken (z. B. aus Homebrew), macOS 14 als Untergrenze
"$ZIEL/ffmpeg" -hide_banner -L | grep -q "Lesser General Public" || { echo "ffmpeg ist nicht LGPL"; exit 1; }
"$ZIEL/ffmpeg" -hide_banner -encoders | grep -q libvpx || { echo "libvpx fehlt"; exit 1; }
"$ZIEL/ffmpeg" -hide_banner -encoders | grep -q libopus || { echo "libopus fehlt"; exit 1; }
for b in "$ZIEL/ffmpeg" "$ZIEL/ffprobe"; do
  if otool -L "$b" | tail -n +2 | grep -vE "^\s*(/usr/lib/|/System/Library/)"; then echo "$b hängt an fremden Bibliotheken"; exit 1; fi
  otool -l "$b" | grep -A3 LC_BUILD_VERSION | grep -q "minos 14.0" || { echo "$b: falsche macOS-Untergrenze"; otool -l "$b" | grep -A3 LC_BUILD_VERSION; exit 1; }
done
"$ZIEL/ffmpeg" -hide_banner -version | head -1
