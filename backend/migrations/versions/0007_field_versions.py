"""Merge per-field: versi terakhir tiap field entity yang disinkronkan.

`field_versions` = {nama_field: versi entity saat field itu terakhir berubah}. Field yang belum tercatat
(baris lama) dianggap berubah pada versi entity saat ini, sehingga perilakunya tetap konservatif (konflik).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TABLES = ("courses", "notes", "tasks")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("field_versions", postgresql.JSONB, nullable=False, server_default="{}"))


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "field_versions")
