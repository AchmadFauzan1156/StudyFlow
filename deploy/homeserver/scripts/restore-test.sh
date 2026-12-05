#!/bin/sh
# Uji pemulihan: ambil snapshot terbaru, pulihkan dump ke Postgres sementara, lalu bandingkan jumlah baris
# dengan database yang berjalan. Tidak menyentuh data produksi. Jalankan minimal sebulan sekali.
set -eu
cd "$(dirname "$0")/.."
. /opt/studyflow/backup.env
export RESTIC_REPOSITORY RESTIC_PASSWORD_FILE

WORK=$(mktemp -d)
NAME=studyflow-restore-test
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; rm -rf "$WORK"; }
trap cleanup EXIT

restic restore latest --tag studyflow --target "$WORK" --include /opt/studyflow/backup-staging
DUMP="$WORK/opt/studyflow/backup-staging/studyflow.dump"
test -s "$DUMP"

docker run -d --name "$NAME" -e POSTGRES_PASSWORD=restore -v "$DUMP:/restore.dump:ro" \
  "$(docker compose config --images | grep pgvector)" >/dev/null
for i in $(seq 60); do docker exec "$NAME" pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done
sleep 2
docker exec "$NAME" psql -U postgres -qc "CREATE ROLE studyflow; CREATE ROLE supabase_auth_admin; CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role;"
docker exec "$NAME" psql -U postgres -qc "CREATE DATABASE studyflow OWNER studyflow;"
docker exec "$NAME" pg_restore -U postgres -d studyflow --exit-on-error /restore.dump

Q="SELECT (SELECT count(*) FROM auth.users) || ' akun, ' || (SELECT count(*) FROM courses) || ' mata kuliah, ' || (SELECT count(*) FROM notes) || ' catatan, ' || (SELECT count(*) FROM documents) || ' dokumen'"
echo "Snapshot : $(docker exec "$NAME" psql -U postgres -d studyflow -tAc "$Q")"
echo "Produksi : $(docker compose exec -T db psql -U postgres -d studyflow -tAc "$Q")"
echo "Pemulihan berhasil (selisih kecil wajar jika ada perubahan setelah backup terakhir)."
