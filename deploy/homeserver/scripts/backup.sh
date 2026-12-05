#!/bin/sh
# Backup harian: dump database + berkas PDF + .env, ke repositori restic terenkripsi.
# Konfigurasi di /opt/studyflow/backup.env (RESTIC_REPOSITORY, RESTIC_PASSWORD_FILE, opsional kredensial rclone).
# Dijalankan oleh studyflow-backup.timer; bisa juga manual: scripts/backup.sh
set -eu
cd "$(dirname "$0")/.."
. /opt/studyflow/backup.env
export RESTIC_REPOSITORY RESTIC_PASSWORD_FILE

DATA_DIR="$(sed -n 's/^DATA_DIR=//p' .env)"
DATA_DIR="${DATA_DIR:-/opt/studyflow/data}"
STAGING=/opt/studyflow/backup-staging
mkdir -p "$STAGING"
chmod 700 "$STAGING"

# Format custom pg_dump: konsisten tanpa menghentikan layanan, dan bisa dipulihkan per tabel.
docker compose exec -T db pg_dump -U postgres -Fc studyflow > "$STAGING/studyflow.dump.tmp"
mv "$STAGING/studyflow.dump.tmp" "$STAGING/studyflow.dump"
cp .env "$STAGING/env"
chmod 600 "$STAGING/env"

restic snapshots >/dev/null 2>&1 || restic init
restic backup --tag studyflow --host studyflow "$STAGING" "$DATA_DIR/storage"
restic forget --tag studyflow --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune
restic check --read-data-subset=5%
echo "Backup selesai: $(date -Is)"
