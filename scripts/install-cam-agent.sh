#!/bin/sh
# Memasang agen kamera RTSP sebagai LaunchAgent macOS di server LAN Mac.
# VM Colima tidak bisa menjangkau kamera di LAN, jadi agen jalan langsung di host (butuh python3 + ffmpeg).
# launchd tidak boleh membaca ~/Documents, jadi agent.py, CA, dan token disalin ke Application Support.
# Jalankan lagi setelah camera/agent.py, CAMERA_TOKEN, atau sertifikat CA berubah.
set -eu
cd "$(dirname "$0")/.."
LABEL=id.reddie.we-photobooth-cam
DEST="$HOME/Library/Application Support/we-photobooth"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PY=$(command -v python3)
FF_DIR=$(dirname "$(command -v ffmpeg)")
TOKEN=$(sed -n 's/^CAMERA_TOKEN=//p' .env)
[ -n "$TOKEN" ] || { echo "CAMERA_TOKEN belum diisi di .env" >&2; exit 1; }

mkdir -p "$DEST"
cp camera/agent.py certs/ca.crt "$DEST/"

umask 077
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$PY</string><string>-I</string><string>$DEST/agent.py</string></array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>$FF_DIR:/usr/bin:/bin</string>
    <key>API_BASE</key><string>https://localhost</string>
    <key>SSL_CERT_FILE</key><string>$DEST/ca.crt</string>
    <key>ALIVE_FILE</key><string>/tmp/wedb-agent.alive</string>
    <key>CAMERA_TOKEN</key><string>$TOKEN</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/we-photobooth-cam.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/we-photobooth-cam.log</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Agen kamera terpasang. Log: ~/Library/Logs/we-photobooth-cam.log"
