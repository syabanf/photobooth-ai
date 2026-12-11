#!/bin/sh
# Mengubah kamera USB di Mac (Canon EOS lewat EOS Webcam Utility atau capture card HDMI) menjadi stream RTSP
# di rtsp://127.0.0.1:8554/canon, supaya agen kamera membacanya seperti kamera IP. Butuh: brew install ffmpeg mediamtx
#
#   scripts/canon-rtsp.sh daftar    tampilkan kamera yang terbaca macOS
#   scripts/canon-rtsp.sh           jalankan di Terminal ini (Ctrl+C untuk berhenti)
#   scripts/canon-rtsp.sh pasang    jalankan otomatis saat login (LaunchAgent)
#   scripts/canon-rtsp.sh lepas     hentikan dan hapus LaunchAgent
#
# Env: KAMERA (nama perangkat; bawaan: cari Canon/EOS/Cam Link/capture), UKURAN dan FPS (bawaan: mode terbesar
# yang didukung kamera; EOS Webcam Utility gratis hanya 1280x720 30 fps).
set -eu
LABEL=id.reddie.we-photobooth-canon
DEST="$HOME/Library/Application Support/we-photobooth"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

devices() {
  ffmpeg -hide_banner -f avfoundation -list_devices true -i "" 2>&1 |
    sed -n '/video devices/,/audio devices/p' | sed -n 's/.*\] \[[0-9]*\] //p' | sed "s/  \[uid:.*//" | grep -v "^Capture screen"
}

pick() {
  [ -n "${KAMERA:-}" ] && { echo "$KAMERA"; return; }
  devices | grep -iE 'canon|eos|cam link|capture|usb video|hdmi' | head -1
}

# ukuran 1x1 selalu ditolak, dan ffmpeg lalu mencetak mode yang didukung; ambil yang terbesar
best_mode() {
  ffmpeg -hide_banner -f avfoundation -video_size 1x1 -i "$1" 2>&1 |
    sed -n 's/.*\] *\([0-9]*\)x\([0-9]*\)@\[\([0-9]*\).*/\1 \2 \3/p' | sort -n -k1,1 -k3,3 | tail -1
}

config() {
  dev=$(pick)
  [ -n "$dev" ] || { echo "Kamera Canon tidak terbaca. Cek kabel dan EOS Webcam Utility, lalu: $0 daftar" >&2; exit 1; }
  if [ -z "${UKURAN:-}" ] || [ -z "${FPS:-}" ]; then
    set -- $(best_mode "$dev")
    [ $# -eq 3 ] || { echo "Mode kamera $dev tidak terbaca; isi UKURAN dan FPS sendiri" >&2; exit 1; }
    UKURAN=${UKURAN:-$1x$2} FPS=${FPS:-$3}
  fi
  echo "Kamera: $dev ($UKURAN, $FPS fps) -> rtsp://127.0.0.1:8554/canon" >&2
  mkdir -p "$DEST"
  # keyframe tiap detik (-g = fps): agen hanya mendekode frame kunci
  cat > "$DEST/mediamtx.yml" <<EOF
logLevel: warn
rtspAddress: 127.0.0.1:8554
rtsp: yes
rtmp: no
hls: no
webrtc: no
srt: no
api: no
paths:
  canon:
    runOnInit: $(command -v ffmpeg) -hide_banner -loglevel error -f avfoundation -framerate $FPS -video_size $UKURAN -pixel_format nv12 -i "$dev" -an -c:v h264_videotoolbox -b:v 6M -g $FPS -f rtsp rtsp://127.0.0.1:\$RTSP_PORT/\$MTX_PATH
    runOnInitRestart: yes
EOF
}

case "${1:-jalan}" in
  daftar) devices ;;
  jalan) config; cd "$DEST"; exec mediamtx mediamtx.yml ;;
  pasang)
    config
    umask 077
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$(command -v mediamtx)</string><string>$DEST/mediamtx.yml</string></array>
  <key>WorkingDirectory</key><string>$DEST</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/we-photobooth-canon.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/we-photobooth-canon.log</string>
</dict>
</plist>
EOF
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "Terpasang. Log: ~/Library/Logs/we-photobooth-canon.log" ;;
  lepas)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "LaunchAgent dihapus." ;;
  *) sed -n 2,10p "$0" >&2; exit 2 ;;
esac
