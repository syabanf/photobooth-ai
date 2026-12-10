#!/bin/sh
# Memasang agen printer (printer/agent.py) sebagai layanan yang menyala sendiri, di komputer yang tersambung
# kabel USB ke printer DNP. OS dikenali sendiri: macOS = LaunchAgent, Linux = systemd --user.
# Windows: jalankan scripts/install-print-agent.ps1.
#   sh scripts/install-print-agent.sh                       server di komputer ini (https://localhost)
#   API_BASE=https://192.168.11.72 sh scripts/install-print-agent.sh   server di komputer lain
# Butuh: python3, driver printer terpasang, CAMERA_TOKEN di .env, certs/ca.crt (server LAN).
# Jalankan lagi setelah printer/agent.py, token, atau sertifikat berubah.
set -eu
cd "$(dirname "$0")/.."
API_BASE=${API_BASE:-https://localhost}
TOKEN=$(sed -n 's/^CAMERA_TOKEN=//p' .env)
PRINTER_NAME=${PRINTER_NAME:-$(sed -n 's/^PRINTER_NAME=//p' .env)}
PRINT_OPTIONS=${PRINT_OPTIONS:-$(sed -n 's/^PRINT_OPTIONS=//p' .env)}
PY=$(command -v python3)
[ -n "$TOKEN" ] || { echo "CAMERA_TOKEN belum diisi di .env" >&2; exit 1; }
lpstat -e 2>/dev/null | grep -iE 'dnp|rx1|ds-?rx' >/dev/null || [ -n "$PRINTER_NAME" ] ||
  echo "Peringatan: belum ada antrean printer DNP di CUPS. Agen tetap dipasang dan menunggu printer." >&2

case "$(uname -s)" in
Darwin)
  # launchd tidak boleh membaca ~/Documents, jadi agen dan CA disalin ke Application Support
  LABEL=id.reddie.we-photobooth-print
  DEST="$HOME/Library/Application Support/we-photobooth"
  PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
  LOG="$HOME/Library/Logs/we-photobooth-print.log"
  mkdir -p "$DEST" "$HOME/Library/LaunchAgents"
  cp printer/agent.py "$DEST/print-agent.py"
  [ -f certs/ca.crt ] && cp certs/ca.crt "$DEST/"
  umask 077
  cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$PY</string><string>-I</string><string>$DEST/print-agent.py</string></array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>API_BASE</key><string>$API_BASE</string>
    <key>SSL_CERT_FILE</key><string>$DEST/ca.crt</string>
    <key>CAMERA_TOKEN</key><string>$TOKEN</string>
    <key>PRINTER_NAME</key><string>$PRINTER_NAME</string>
    <key>PRINT_OPTIONS</key><string>$PRINT_OPTIONS</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
PL
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  echo "Agen printer terpasang (macOS). Log: $LOG"
  ;;
Linux)
  DEST="$HOME/.local/share/we-photobooth"
  UNIT="$HOME/.config/systemd/user/we-photobooth-print.service"
  mkdir -p "$DEST" "$(dirname "$UNIT")"
  cp printer/agent.py "$DEST/print-agent.py"
  [ -f certs/ca.crt ] && cp certs/ca.crt "$DEST/"
  umask 077
  printf 'CAMERA_TOKEN=%s\nAPI_BASE=%s\nSSL_CERT_FILE=%s\nPRINTER_NAME=%s\nPRINT_OPTIONS=%s\n' \
    "$TOKEN" "$API_BASE" "$DEST/ca.crt" "$PRINTER_NAME" "$PRINT_OPTIONS" > "$DEST/print-agent.env"
  cat > "$UNIT" <<UN
[Unit]
Description=Agen printer WE Photobooth
After=network-online.target cups.service

[Service]
EnvironmentFile=$DEST/print-agent.env
ExecStart=$PY -I $DEST/print-agent.py
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
UN
  systemctl --user daemon-reload
  systemctl --user enable --now we-photobooth-print.service
  loginctl enable-linger "$(id -un)" 2>/dev/null || true  # tetap jalan tanpa login
  echo "Agen printer terpasang (Linux). Log: journalctl --user -u we-photobooth-print -f"
  ;;
*)
  echo "OS $(uname -s) tidak dikenali. Di Windows pakai scripts/install-print-agent.ps1" >&2
  exit 1
  ;;
esac
