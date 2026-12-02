#!/bin/sh
# Membuat sertifikat HTTPS untuk server LAN (nginx di docker-compose.lan.yml).
# - certs/ca.crt     : root CA lokal. Dibuat sekali, dipasang di tiap perangkat kiosk.
# - certs/server.crt : sertifikat server untuk IP Mac ini, <nama>.local, dan localhost.
# Jalankan lagi kalau IP Mac berubah. CA lama dipakai ulang, jadi perangkat tidak perlu memasang ulang.
# Tambahan IP atau nama: EXTRA_SAN="IP:192.168.1.50,DNS:booth.lan" sh scripts/make-cert.sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p certs
umask 077

if [ ! -f certs/ca.key ]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -sha256 \
    -subj "/CN=WE Photobooth LAN CA" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -keyout certs/ca.key -out certs/ca.crt
fi

san="DNS:localhost,IP:127.0.0.1"
host=$(scutil --get LocalHostName 2>/dev/null || hostname -s)
[ -n "$host" ] && san="$san,DNS:$host.local"
for ip in $(ifconfig | awk '/inet / && $2 != "127.0.0.1" {print $2}'); do
  san="$san,IP:$ip"
done
[ -n "${EXTRA_SAN:-}" ] && san="$san,$EXTRA_SAN"

openssl req -newkey rsa:2048 -nodes -sha256 -subj "/CN=$host.local" \
  -keyout certs/server.key -out certs/server.csr
# 825 hari: batas maksimal yang diterima Safari dan iOS.
printf 'subjectAltName=%s\nbasicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n' "$san" > certs/server.ext
openssl x509 -req -in certs/server.csr -CA certs/ca.crt -CAkey certs/ca.key -CAcreateserial \
  -days 825 -sha256 -extfile certs/server.ext -out certs/server.crt
rm -f certs/server.csr certs/server.ext
chmod 644 certs/ca.crt certs/server.crt

echo "Sertifikat berlaku untuk: $san"
