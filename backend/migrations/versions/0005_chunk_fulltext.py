"""Pencarian hybrid: indeks teks penuh untuk potongan dokumen.

Kolom tsvector dihasilkan otomatis dari teks (konfigurasi 'simple': tanpa stemming, cocok untuk istilah dan
singkatan bahasa apa pun) dan diindeks GIN. Dipakai bersama pencarian vektor lalu digabung dengan RRF.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-06
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE document_chunks ADD COLUMN search_tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED"
    )
    op.execute("CREATE INDEX ix_document_chunks_search_tsv ON document_chunks USING gin (search_tsv)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_document_chunks_search_tsv")
    op.execute("ALTER TABLE document_chunks DROP COLUMN IF EXISTS search_tsv")
