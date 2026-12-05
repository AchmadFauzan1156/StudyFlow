"""Notifikasi perubahan status job chat (LISTEN/NOTIFY) untuk streaming SSE ke aplikasi.

Trigger mengirim pg_notify('chat_events', <thread_id>) setiap status job chat_answer berubah. Notifikasi
baru terkirim saat transaksi commit, jadi pesan jawaban yang ditulis di transaksi yang sama sudah terlihat.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-06
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION notify_chat_job() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NEW.type = 'chat_answer' AND NEW.status IS DISTINCT FROM OLD.status THEN
            PERFORM pg_notify('chat_events', NEW.source_id::text);
          END IF;
          RETURN NEW;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER ai_jobs_chat_notify AFTER UPDATE OF status ON ai_jobs "
        "FOR EACH ROW EXECUTE FUNCTION notify_chat_job()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS ai_jobs_chat_notify ON ai_jobs")
    op.execute("DROP FUNCTION IF EXISTS notify_chat_job()")
