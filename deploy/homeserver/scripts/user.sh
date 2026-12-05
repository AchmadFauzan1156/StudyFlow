#!/bin/sh
# Kelola akun StudyFlow (pendaftaran publik ditutup). Jalankan di host, dari folder deploy/homeserver.
#
#   scripts/user.sh list
#   scripts/user.sh create nama@contoh.com      # kata sandi acak dicetak sekali
#   scripts/user.sh reset  nama@contoh.com      # kata sandi baru dicetak sekali
#   scripts/user.sh delete nama@contoh.com
#
# Memanggil API admin GoTrue dari dalam jaringan Docker dengan token service_role berumur 60 detik.
# Endpoint admin diblokir Caddy, jadi tidak bisa dipakai dari internet.
set -eu
cd "$(dirname "$0")/.."

ACTION="${1:-}"
EMAIL="${2:-}"
case "$ACTION" in
  list) ;;
  create|reset|delete) [ -n "$EMAIL" ] || { echo "Email wajib diisi" >&2; exit 2; } ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac

docker compose exec -T -e ACTION="$ACTION" -e EMAIL="$EMAIL" api python - <<'PY'
import json, os, secrets, sys, time, urllib.error, urllib.request

import jwt

secret = os.environ["STUDYFLOW_JWT_HS256_SECRET"]
now = int(time.time())
token = jwt.encode({"role": "service_role", "aud": "authenticated", "iat": now, "exp": now + 60}, secret, "HS256")
base = "http://auth:9999/admin/users"


def call(method, url, body=None):
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            raw = res.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        sys.exit(f"Gagal ({exc.code}): {exc.read().decode(errors='replace')}")


def find(email):
    users = call("GET", f"{base}?per_page=1000").get("users", [])
    match = [u for u in users if u.get("email", "").lower() == email.lower()]
    if not match:
        sys.exit(f"Akun {email} tidak ditemukan")
    return match[0]


action, email = os.environ["ACTION"], os.environ["EMAIL"].strip()
if action == "list":
    for u in call("GET", f"{base}?per_page=1000").get("users", []):
        print(f"{u['email']:<40} dibuat {u['created_at'][:10]}  terakhir masuk {(u.get('last_sign_in_at') or '-')[:10]}")
elif action == "create":
    password = secrets.token_urlsafe(12)
    call("POST", base, {"email": email, "password": password, "email_confirm": True})
    print(f"Akun dibuat: {email}\nKata sandi: {password}\nSampaikan lewat jalur pribadi; minta pemilik menggantinya.")
elif action == "reset":
    password = secrets.token_urlsafe(12)
    call("PUT", f"{base}/{find(email)['id']}", {"password": password})
    print(f"Kata sandi baru untuk {email}: {password}")
elif action == "delete":
    call("DELETE", f"{base}/{find(email)['id']}")
    print(f"Akun {email} dihapus. Data aplikasinya tetap ada di database sampai dibersihkan manual.")
PY
