# StudyFlow di home server

Backend, database, autentikasi, dan penyimpanan PDF berjalan di satu mesin rumah (Debian) dengan Docker Compose.
Satu-satunya layanan di luar rumah adalah API AI (Google Gemini). Akses dari internet lewat Tailscale Funnel,
jadi koneksi CGNAT tidak menjadi masalah dan tidak ada port router yang dibuka.

```
Aplikasi ──HTTPS──> Tailscale Funnel ──> Caddy :8080 (loopback)
                                          ├── /auth/v1/*  -> GoTrue (akun, token)
                                          └── lainnya     -> API FastAPI
                     Worker AI ── Gemini API
                     PostgreSQL + pgvector  ·  folder PDF  ·  backup restic harian
```

Berkas deploy ada di `deploy/homeserver/`. Di server, repo berada di `/opt/studyflow/app` dan data di
`/opt/studyflow/data`.

## Pemasangan pertama

Prasyarat: Docker dengan Compose v2, Tailscale yang sudah login, dan `restic` (`apt install restic`).

```sh
git clone https://github.com/AchmadFauzan1156/StudyFlow.git /opt/studyflow/app
cd /opt/studyflow/app/deploy/homeserver
cp .env.example .env && chmod 600 .env
# Isi PUBLIC_URL (https://<mesin>.<tailnet>.ts.net), rahasia (openssl rand -hex 32), dan STUDYFLOW_AI_API_KEY.
mkdir -p /opt/studyflow/data/storage /opt/studyflow/data/postgres
chown 10001 /opt/studyflow/data/storage   # pengguna non-root di image backend
docker compose up -d --build
tailscale funnel --bg --https=443 http://127.0.0.1:8080
```

Cek: `curl https://<mesin>.<tailnet>.ts.net/health/ready` harus membalas `"status":"ok"`.

Aplikasi diarahkan ke server lewat `local.properties` saat build:

```properties
studyflow.supabase.url=https\://<mesin>.<tailnet>.ts.net
studyflow.supabase.publishableKey=studyflow-homeserver
studyflow.api.baseUrl=https\://<mesin>.<tailnet>.ts.net
studyflow.api.baseUrl.android=https\://<mesin>.<tailnet>.ts.net
```

GoTrue tidak memeriksa `publishableKey`, tetapi aplikasi tetap mengirimnya, jadi isi dengan teks apa saja.

## Akun pengguna

Pendaftaran publik ditutup dan tidak ada email. Akun dibuat dan direset di server:

```sh
cd /opt/studyflow/app/deploy/homeserver
scripts/user.sh create nama@contoh.com    # mencetak kata sandi acak sekali
scripts/user.sh reset  nama@contoh.com
scripts/user.sh list
scripts/user.sh delete nama@contoh.com
```

Endpoint admin GoTrue diblokir Caddy (`/auth/v1/admin*` membalas 404), jadi hanya bisa dipakai dari host.

## Operasi harian

| Keperluan | Perintah (di `deploy/homeserver`) |
| --- | --- |
| Status layanan | `docker compose ps` |
| Log API atau worker | `docker compose logs -f --tail 100 api worker` |
| Memperbarui ke versi terbaru | `git -C /opt/studyflow/app pull && docker compose up -d --build` |
| Restart satu layanan | `docker compose restart api` |
| Masuk ke database | `docker compose exec db psql -U postgres -d studyflow` |

Migrasi database berjalan otomatis setiap container `api` dimulai (`alembic upgrade head`).

Log API dan worker berformat JSON, satu baris per kejadian. Setiap permintaan tercatat dengan `request_id`
(sama dengan header `X-Request-ID` di respons), `user_id`, `status`, dan `duration_ms`. Contoh:

```sh
docker compose logs --no-log-prefix api | grep '"status": 5'          # error server
docker compose logs --no-log-prefix api | grep '<request_id dari aplikasi>'
docker compose logs --no-log-prefix worker | grep -v '"level": "info"'  # peringatan dan error worker
```

Pengaman otomatis:

- Setiap pengguna dibatasi `STUDYFLOW_RATE_LIMIT_PER_MINUTE` permintaan per menit (default 300); lebih dari
  itu dibalas 429 dengan header `Retry-After`. Kuota AI harian diatur terpisah.
- Worker membersihkan data sementara saat mulai lalu tiap 24 jam: bukti idempotensi sync lebih dari 90 hari dan
  job AI selesai lebih dari 30 hari yang tidak dirujuk hasil apa pun. Catatan yang dihapus pengguna (tombstone)
  tidak dibersihkan agar perangkat yang lama offline tetap tahu catatan itu sudah dihapus.

## Backup dan pemulihan

`studyflow-backup.timer` menjalankan `scripts/backup.sh` setiap hari pukul 02.30. Isinya dump database
(`pg_dump -Fc`), folder PDF, dan `.env`, disimpan terenkripsi oleh `restic`. Retensi: 7 harian, 4 mingguan,
6 bulanan. Konfigurasi ada di `/opt/studyflow/backup.env`; kata sandi repositori ada di
`/opt/studyflow/backup-password`.

**Simpan salinan `backup-password` di luar server** (pengelola kata sandi). Tanpa kata sandi itu, backup
tidak bisa dibuka.

Repositori saat ini berada di disk yang sama (`/opt/studyflow/backups/restic`). Itu hanya melindungi dari
kesalahan dan kerusakan data, tidak dari disk rusak. Untuk salinan di luar rumah, ubah `RESTIC_REPOSITORY` di
`backup.env`, mis. `rclone:gdrive:studyflow-backup` setelah `rclone config`.

Uji pemulihan (minimal sebulan sekali, tidak menyentuh data produksi):

```sh
scripts/restore-test.sh
```

Pemulihan sungguhan ke server baru:

1. Pasang seperti di atas, tetapi jangan jalankan `docker compose up` dulu.
2. `restic restore latest --target /tmp/pulih`, lalu salin `env` hasil restore menjadi `.env` dan folder
   `storage` ke `/opt/studyflow/data/storage`.
3. `docker compose up -d db`, tunggu sehat, lalu
   `docker compose exec -T db pg_restore -U postgres -d studyflow --clean --if-exists < /tmp/pulih/opt/studyflow/backup-staging/studyflow.dump`.
4. `docker compose up -d`.

## Keamanan

- Tidak ada port yang dibuka di router. Postgres, GoTrue, dan API hanya ada di jaringan Docker; Caddy hanya
  mendengar di `127.0.0.1`.
- Token ditandatangani GoTrue dengan `JWT_SECRET` (HS256) dan diverifikasi backend dengan rahasia yang sama.
- Rahasia hanya ada di `.env` (izin `600`) dan di backup terenkripsi.
- Hapus Funnel kapan saja dengan `tailscale funnel --https=443 off`; aplikasi tetap jalan offline.
