#!/usr/bin/env bash
# =============================================================================
# Sunnify native tools for Android: ffmpeg, ffprobe and qjs
# =============================================================================
# Usage: android/native/build.sh [--work DIR] [arm64-v8a] [x86_64]
#
# Builds both ABIs unless one is named, from the pinned source releases below,
# and puts them where the app picks them up:
#   android/app/src/main/jniLibs/<abi>/{libffmpeg,libffprobe,libqjs}.so
# They are programs, not libraries. Android only runs files an app installed
# as native libraries, and only installs those named lib*.so.
#
# Everything else stays in the work folder (default $TMPDIR/sunnify-native),
# which can be deleted at any time and keeps the downloads for the next run.
#
# -----------------------------------------------------------------------------
# Bumping a pin
# -----------------------------------------------------------------------------
#   1. FFmpeg stays on the release the desktop builds bundle: FFMPEG_MAC_VERSION
#      in .github/workflows/release-build.yml. The others take the newest stable
#      release of their project. yt-dlp accepts any quickjs-ng and warns below
#      the _QJS_MIN_RECOMMENDED in its jsc/_builtin/quickjs.py.
#   2. Change the version below and get the new SHA256 from the project itself:
#        FFmpeg      gpg --verify the .asc beside the tarball, with the key from
#                    https://ffmpeg.org/ffmpeg-devel.asc
#                    (FCF986EA15E6E293A5644F10B4322F04D67658D8), then shasum it
#        LAME        "sha256sum" in https://sourceforge.net/projects/lame/best_release.json
#        Opus        https://downloads.xiph.org/releases/opus/SHA256SUMS.txt
#        quickjs-ng  publishes none for its source: shasum the tag's tarball and
#                    compare with https://formulae.brew.sh/api/formula/quickjs-ng.json
#   3. Run this script, then convert one song per format on a device.
# A download that does not match its SHA256 stops the build before it is unpacked.
# -----------------------------------------------------------------------------
set -euo pipefail

NDK_VERSION=30.0.16248370
MIN_SDK=30

FFMPEG_VERSION=9.1
FFMPEG_SHA256=1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433
LAME_VERSION=4.1
LAME_SHA256=9e429838b6f7d222c1c8b13aba22adf51a3dbb5e85ef835a1a9dc3d17967bb11
OPUS_VERSION=1.6.1
OPUS_SHA256=6ffcb593207be92584df15b32466ed64bbec99109f007c82205f0194572411a1
QUICKJS_VERSION=0.19.0
QUICKJS_SHA256=99e20b45dc75293abad3a795957de1a5302e16bdbc707c93550aaf20c9891baf

FFMPEG_URL="https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz"
LAME_URL="https://downloads.sourceforge.net/project/lame/lame/${LAME_VERSION}/lame-${LAME_VERSION}.tar.gz"
OPUS_URL="https://downloads.xiph.org/releases/opus/opus-${OPUS_VERSION}.tar.gz"
QUICKJS_URL="https://github.com/quickjs-ng/quickjs/archive/refs/tags/v${QUICKJS_VERSION}.tar.gz"

# the video parsers are for yt-dlp's stream copies, when a song has no audio-only stream
# shellcheck disable=SC2054 # the commas are ffmpeg's
FFMPEG_PARTS=(
  --enable-protocol=file,pipe
  --enable-demuxer=aac,ac3,eac3,flac,matroska,mov,mp3,mpegts,ogg,wav
  --enable-decoder=aac,aac_latm,ac3,alac,eac3,flac,mp3,opus,vorbis
  --enable-decoder=pcm_f32le,pcm_s16be,pcm_s16le,pcm_s24le,pcm_s32le,pcm_u8
  --enable-parser=aac,aac_latm,ac3,av1,flac,h264,hevc,mpegaudio,opus,vorbis,vp8,vp9
  --enable-encoder=aac,flac,libmp3lame,libopus,pcm_s16le
  --enable-muxer=flac,ipod,matroska,mp3,mp4,opus,wav,webm
  --enable-bsf=aac_adtstoasc,extract_extradata,setts
  --enable-filter=aresample
)

die() { echo "build.sh: $*" >&2; exit 1; }

usage() { sed -n '/^# Usage/,/^# which can/p' "$0" | sed 's/^# \{0,1\}//'; }

sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }

fetch() { # url sha256 file
  local file="$work/downloads/$3" got
  if [ ! -f "$file" ] || [ "$(sha256 "$file")" != "$2" ]; then
    # a mirror that stops answering counts as a failed try, not as a wait without end
    curl -fsSL --retry 5 --retry-delay 5 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 \
      -o "$file.part" "$1" || die "could not download $1"
    mv "$file.part" "$file"
  fi
  got="$(sha256 "$file")"
  [ "$got" = "$2" ] || die "$3 does not match its pinned SHA256: expected $2, got $got"
}

unpack() { mkdir -p "$2"; tar -xf "$work/downloads/$1" -C "$2" --strip-components=1; }

# a clean environment: LDFLAGS or CPATH from the caller's shell would reach the compilers
quiet() { # name command...
  local log="$dir/$1.log"
  shift
  env -i PATH="$dir/bin:$PATH" TMPDIR="${TMPDIR:-/tmp}" LC_ALL=C SOURCE_DATE_EPOCH=0 \
    CC=android-cc AR=android-ar NM=android-nm RANLIB=android-ranlib STRIP=android-strip \
    ${DEVELOPER_DIR:+DEVELOPER_DIR="$DEVELOPER_DIR"} "$@" >"$log" 2>&1 \
    || { tail -n 40 "$log" >&2; die "failed, full log in $log"; }
}

# android devices with 16 KB pages do not start a program aligned for less
check_program() {
  local file="$1" headers dynamic
  headers="$("$llvm/llvm-readelf" -hlW "$file")"
  dynamic="$("$llvm/llvm-readelf" -dW "$file")"
  grep -Eq 'Type: +DYN' <<<"$headers" || die "$file is not position independent"
  grep -q '/system/bin/linker64' <<<"$headers" || die "$file is not an Android program"
  awk '$1 == "LOAD" { n++; if ($NF != "0x4000") bad = 1 } END { exit bad || !n }' <<<"$headers" \
    || die "$file has segments that are not aligned to 16 KB"
  if grep -q TEXTREL <<<"$dynamic"; then die "$file has text relocations"; fi
  if grep NEEDED <<<"$dynamic" | grep -Evq '\[lib(c|m|dl)\.so\]'; then
    die "$file needs a library Android does not promise: $(grep NEEDED <<<"$dynamic")"
  fi
  if LC_ALL=C grep -aqF -e "$dir" -e "$ndk/toolchains" "$file"; then die "$file names a folder of this machine"; fi
}

build_abi() {
  local abi="$1" triple arch
  local -a asm=()
  case "$abi" in
    arm64-v8a) triple=aarch64-linux-android arch=aarch64 ;;
    # its assembly needs nasm on every build machine, and only emulators and Chromebooks run it
    x86_64) triple=x86_64-linux-android arch=x86_64 asm=(--disable-x86asm) ;;
  esac
  dir="$work/$abi"
  rm -rf "$dir"
  mkdir -p "$dir/bin" "$dir/out"

  # names without a path, because ffmpeg prints its configure line
  local tool
  for tool in ar nm ranlib strip; do ln -s "$llvm/llvm-$tool" "$dir/bin/android-$tool"; done
  ln -s "$ndk/prebuilt/$host/bin/make" "$dir/bin/make" # the same make everywhere, installed or not
  printf '#!/bin/sh\nexec "%s/clang" --target=%s%s "$@"\n' "$llvm" "$triple" "$MIN_SDK" >"$dir/bin/android-cc"
  # answers for the one library ffmpeg asks pkg-config about, so no host copy can leak in
  cat >"$dir/bin/android-pkg-config" <<'EOF'
#!/bin/sh
case "$*" in
  *--cflags*) echo "-I../deps/include/opus" ;;
  *--libs*) echo "-L../deps/lib -lopus -lm" ;;
esac
EOF
  chmod +x "$dir/bin/android-cc" "$dir/bin/android-pkg-config"

  local flags="-ffunction-sections -fdata-sections -fstack-protector-strong -D_FORTIFY_SOURCE=2"
  local unmap="-ffile-prefix-map=$dir=."
  # clang would work these out with the build machine's libm, and macOS and Linux round differently
  local runtime_math="-fno-builtin-cos -fno-builtin-sin"
  local -a cross=(--host="$triple" --prefix="$dir/deps" --disable-shared --enable-static --disable-dependency-tracking)
  (
    echo "[$abi] LAME $LAME_VERSION"
    unpack lame.tar.gz "$dir/lame"
    cd "$dir/lame"
    quiet lame-configure ./configure "${cross[@]}" --disable-frontend --disable-decoder CFLAGS="-O3 $flags $unmap"
    quiet lame-make make -j"$jobs" install

    echo "[$abi] Opus $OPUS_VERSION"
    unpack opus.tar.gz "$dir/opus"
    cd "$dir/opus"
    quiet opus-configure ./configure "${cross[@]}" --disable-doc --disable-extra-programs CFLAGS="-O3 $flags $unmap"
    quiet opus-make make -j"$jobs" install

    echo "[$abi] FFmpeg $FFMPEG_VERSION"
    unpack ffmpeg.tar.xz "$dir/ffmpeg"
    cd "$dir/ffmpeg"
    quiet ffmpeg-configure ./configure \
      --enable-cross-compile --target-os=android --arch="$arch" ${asm[@]+"${asm[@]}"} \
      --cc=android-cc --ar=android-ar --nm=android-nm --ranlib=android-ranlib --strip=android-strip \
      --host-cc=cc --pkg-config=android-pkg-config \
      --extra-cflags="$flags $runtime_math -I../deps/include" \
      --extra-ldflags="-L../deps/lib -Wl,--gc-sections" \
      --disable-autodetect --disable-everything --disable-network --disable-debug --disable-doc \
      --disable-avdevice --disable-swscale --disable-ffplay \
      --enable-libmp3lame --enable-libopus "${FFMPEG_PARTS[@]}"
    # google's macOS and Linux clang introduce themselves differently, and ffmpeg keeps that line
    sed -i.orig "s/^#define CC_IDENT .*/#define CC_IDENT \"clang from NDK $NDK_VERSION\"/" config.h
    quiet ffmpeg-make make -j"$jobs" ffmpeg ffprobe

    echo "[$abi] quickjs-ng $QUICKJS_VERSION"
    unpack quickjs.tar.gz "$dir/quickjs"
    cd "$dir/quickjs"
    # the sources and settings of upstream's release build of qjs, without needing cmake
    # shellcheck disable=SC2086 # flags is a list
    quiet quickjs-make android-cc -std=gnu11 -O3 -DNDEBUG -D_GNU_SOURCE -DQUICKJS_NG_BUILD -funsigned-char $flags \
      -Wl,--gc-sections -o qjs qjs.c quickjs.c quickjs-libc.c libregexp.c libunicode.c dtoa.c \
      gen/repl.c gen/standalone.c -lm -ldl
  )

  local name
  for name in ffmpeg/ffmpeg ffmpeg/ffprobe quickjs/qjs; do
    "$llvm/llvm-strip" --strip-all -o "$dir/out/lib${name#*/}.so" "$dir/$name"
    check_program "$dir/out/lib${name#*/}.so"
  done
}

# renamed into place at the end, so Ctrl+C or a full disk never leaves half a program or half a set
install_abis() {
  local abi file name
  trap 'rm -f "$jni"/*/*.part' EXIT
  for abi in "$@"; do
    mkdir -p "$jni/$abi"
    for file in "$work/$abi/out"/*.so; do cp "$file" "$jni/$abi/${file##*/}.part"; done
  done
  for abi in "$@"; do
    for file in "$work/$abi/out"/*.so; do
      name="$abi/${file##*/}"
      mv "$jni/$name.part" "$jni/$name"
      echo "$(sha256 "$jni/$name")  $name  $(wc -c <"$jni/$name" | tr -d ' ') bytes"
    done
  done
}

unset CDPATH # with it, cd prints where it went
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
jni="$root/android/app/src/main/jniLibs"
work="${TMPDIR:-/tmp}/sunnify-native"
abis=()
while [ $# -gt 0 ]; do
  case "$1" in
    --work) [ $# -gt 1 ] || die "--work needs a folder"; work="$2"; shift ;;
    -h | --help) usage; exit 0 ;;
    arm64-v8a | x86_64) abis+=("$1") ;;
    *) usage >&2; die "unknown argument: $1" ;;
  esac
  shift
done
[ ${#abis[@]} -gt 0 ] || abis=(arm64-v8a x86_64)
mkdir -p "$work/downloads"
work="$(cd "$work" && pwd -P)"
case "$work" in *[[:space:]]*) die "the work folder must not have spaces in its path: $work" ;; esac

# GitHub's runners name an older NDK in ANDROID_NDK_HOME and keep the pinned one in ANDROID_HOME
ndk=""
for dir in "${ANDROID_NDK_HOME:-}" "${ANDROID_HOME:-}/ndk/$NDK_VERSION"; do
  if grep -qsxF "Pkg.BaseRevision = $NDK_VERSION" "$dir/source.properties"; then
    ndk="$(cd "$dir" && pwd -P)"
    break
  fi
done
[ -n "$ndk" ] || die "NDK $NDK_VERSION is missing. Looked in ANDROID_NDK_HOME (${ANDROID_NDK_HOME:-not set})" \
  "and ANDROID_HOME (${ANDROID_HOME:-not set}). To install it: sdkmanager \"ndk;$NDK_VERSION\""
case "$(uname -s)" in
  Darwin) host=darwin-x86_64 jobs="$(sysctl -n hw.ncpu)" ;; # the folder's name; its tools are universal
  Linux)
    host=linux-x86_64 jobs="$(nproc)"
    command -v xz >/dev/null || die "xz is needed to unpack FFmpeg (xz-utils)"
    ;;
  *) die "builds on macOS and Linux only" ;;
esac
llvm="$ndk/toolchains/llvm/prebuilt/$host/bin"
"$llvm/clang" --version >/dev/null 2>&1 || die "the compiler in $ndk does not run here, install the NDK again"
command -v curl >/dev/null || die "curl is needed to download the sources"

# an Xcode whose licence was never accepted refuses to run cc; the command line tools do not ask
if [ "$host" = darwin-x86_64 ] && ! cc --version >/dev/null 2>&1; then
  export DEVELOPER_DIR=/Library/Developer/CommandLineTools
fi
cc --version >/dev/null 2>&1 || die "a C compiler for this machine is needed too (cc)"

fetch "$FFMPEG_URL" "$FFMPEG_SHA256" ffmpeg.tar.xz
fetch "$LAME_URL" "$LAME_SHA256" lame.tar.gz
fetch "$OPUS_URL" "$OPUS_SHA256" opus.tar.gz
fetch "$QUICKJS_URL" "$QUICKJS_SHA256" quickjs.tar.gz

for abi in "${abis[@]}"; do build_abi "$abi"; done
install_abis "${abis[@]}"
