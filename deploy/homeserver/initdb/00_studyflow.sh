#!/bin/sh
# Dijalankan sekali saat volume database masih kosong.
# - Database `studyflow` milik role aplikasi `studyflow`.
# - Skema `auth` milik `supabase_auth_admin` untuk GoTrue (meniru tata letak Supabase).
# - Role anon/authenticated ada agar migrasi bisa mencabut haknya (RLS default-deny tetap diuji).
set -eu

psql -v ON_ERROR_STOP=1 --username postgres --dbname postgres \
  -v app_pw="$APP_DB_PASSWORD" -v auth_pw="$AUTH_DB_PASSWORD" <<'SQL'
CREATE ROLE studyflow LOGIN PASSWORD :'app_pw';
CREATE ROLE supabase_auth_admin LOGIN NOINHERIT CREATEROLE PASSWORD :'auth_pw';
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN;
CREATE DATABASE studyflow OWNER studyflow;
SQL

psql -v ON_ERROR_STOP=1 --username postgres --dbname studyflow <<'SQL'
-- pgvector bukan extension "trusted"; dibuat superuser agar migrasi aplikasi tidak butuh hak superuser.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA auth AUTHORIZATION supabase_auth_admin;
GRANT CONNECT ON DATABASE studyflow TO supabase_auth_admin;
ALTER ROLE supabase_auth_admin SET search_path = auth;
SQL
