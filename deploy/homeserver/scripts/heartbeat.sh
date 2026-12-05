#!/bin/sh
# Pemantau luar (dead man's switch): tiap 5 menit cek /health/ready lewat alamat publik, lalu lapor ke layanan
# luar seperti Healthchecks.io. Kalau listrik, internet, atau server mati, ping berhenti dan layanan luar yang
# mengirim notifikasi. Konfigurasi di /opt/studyflow/monitor.env: HEARTBEAT_URL=https://hc-ping.com/<uuid>
# Dijalankan oleh studyflow-heartbeat.timer; tanpa HEARTBEAT_URL skrip hanya mencetak hasil cek.
set -u
cd "$(dirname "$0")/.."

HEARTBEAT_URL=""
[ -f /opt/studyflow/monitor.env ] && . /opt/studyflow/monitor.env
PUBLIC_URL="$(sed -n 's/^PUBLIC_URL=//p' .env)"

body="$(curl -fsS --max-time 15 "$PUBLIC_URL/health/ready" 2>&1)"
status=$?
echo "health/ready: ${body}"

[ -n "$HEARTBEAT_URL" ] || exit "$status"
if [ "$status" -eq 0 ]; then
  curl -fsS --max-time 10 --retry 3 -o /dev/null "$HEARTBEAT_URL"
else
  # Endpoint /fail Healthchecks.io langsung menandai gagal, dengan isi respons sebagai keterangan.
  curl -fsS --max-time 10 --retry 3 -o /dev/null --data-raw "$body" "$HEARTBEAT_URL/fail"
fi
exit "$status"
