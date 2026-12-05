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
| Memperbarui ke versi terbaru | `git -C /opt/studyflow/app pull && docker compose up -d --build && docker compose restart caddy` |
| Restart satu layanan | `docker compose restart api` |
| Masuk ke database | `docker compose exec db psql -U postgres -d studyflow` |

Migrasi database berjalan otomatis setiap container `api` dimulai (`alembic upgrade head`).

`Caddyfile` dipasang sebagai satu berkas, jadi Caddy tetap memakai isi lama setelah `git pull` sampai
container-nya di-restart; karena itu perintah pembaruan selalu diakhiri `docker compose restart caddy`.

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

## Pemantauan

Tiga lapis, dari dalam ke luar:

1. **Uptime Kuma** (container `uptime-kuma`) memeriksa layanan dari dalam rumah dan mengirim notifikasi
   (Telegram, ntfy, email, dan lain-lain). Antarmukanya hanya di loopback host. Buka dari laptop:
   ```powershell
   ssh -N -L 3001:127.0.0.1:3001 studyflow-server
   ```
   lalu buka `http://localhost:3001`, buat akun admin pada kunjungan pertama, dan tambahkan monitor:

   | Monitor | Jenis | URL / target | Arti bila gagal |
   | --- | --- | --- | --- |
   | API siap | HTTP(s), harus 200 | `http://api:8000/health/ready` | Database, antrean, atau API bermasalah |
   | Auth | HTTP(s) | `http://auth:9999/health` | Login dan refresh token gagal |
   | Pintu publik | HTTP(s) | `https://<mesin>.<tailnet>.ts.net/health/live` | Funnel atau Caddy mati |
   | Antrean AI | HTTP(s) - Keyword `studyflow_ai_queue_oldest_seconds 0` | `http://api:8000/metrics` | Ada job yang menunggu (lihat juga log worker) |

2. **Pemantau luar** (`studyflow-heartbeat.timer`) tiap 5 menit mengecek `/health/ready` lewat alamat publik dan
   melapor ke [Healthchecks.io](https://healthchecks.io) (gratis). Bila server, listrik, atau internet rumah mati,
   laporan berhenti dan Healthchecks.io yang mengirim notifikasi. Buat check dengan periode 5 menit dan grace
   10 menit, lalu:
   ```sh
   echo 'HEARTBEAT_URL=https://hc-ping.com/<uuid>' > /opt/studyflow/monitor.env && chmod 600 /opt/studyflow/monitor.env
   cp /opt/studyflow/app/deploy/homeserver/systemd/studyflow-heartbeat.* /etc/systemd/system/
   systemctl daemon-reload && systemctl enable --now studyflow-heartbeat.timer
   ```

3. **Sentry** (opsional) mengumpulkan galat API dan worker beserta jejaknya. Isi `STUDYFLOW_SENTRY_DSN` di `.env`
   lalu `docker compose up -d`. Data pribadi, header, dan isi permintaan tidak dikirim.

Metrik format Prometheus ada di `http://api:8000/metrics` (hanya jaringan internal; Caddy membalas 404 dari
internet): jumlah job AI per jenis dan status, umur job tertua yang menunggu, job gagal 24 jam per kode galat,
kuota AI global hari ini dan batasnya, pengguna AI hari ini, serta versi dokumen per status. Dari host:

```sh
docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/metrics').read().decode())"
```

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
