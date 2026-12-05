"""Pembersihan berkala data yang hanya dibutuhkan sementara.

Tombstone entity (baris dengan deleted_at) sengaja TIDAK dihapus: klien yang lama offline baru tahu sebuah
catatan dihapus dari tombstone itu saat pull. Menghapusnya akan membuat data terhapus muncul lagi di perangkat
tersebut. Untuk beberapa pengguna, ukurannya tidak berarti.
"""

from datetime import timedelta

from sqlalchemy import delete, exists, func
from sqlalchemy.orm import Session

from app.db.models import AIJob, ChatMessage, Quiz, Summary, SyncMutation

FINISHED_JOB_STATUSES = ("succeeded", "failed")


def purge_expired(session: Session, *, mutation_retention_days: int, job_retention_days: int) -> dict[str, int]:
    """Menghapus bukti idempotensi push dan job AI selesai tanpa rujukan yang melewati masa simpan.

    Yang terhapus terutama job indeks dokumen, job pembersihan dokumen, dan job ringkasan/kuis yang gagal.
    Mengembalikan jumlah baris per tabel.
    """
    mutations = session.execute(
        delete(SyncMutation).where(
            SyncMutation.created_at < func.now() - timedelta(days=mutation_retention_days)
        )
    ).rowcount
    jobs = session.execute(
        delete(AIJob).where(
            AIJob.status.in_(FINISHED_JOB_STATUSES),
            AIJob.updated_at < func.now() - timedelta(days=job_retention_days),
            # Job yang masih dirujuk hasil atau pesan chat dipertahankan (FK dan status pesan bergantung padanya).
            ~exists().where(Summary.job_id == AIJob.id),
            ~exists().where(Quiz.job_id == AIJob.id),
            ~exists().where(ChatMessage.job_id == AIJob.id),
        )
    ).rowcount
    session.commit()
    return {"sync_mutations": mutations, "ai_jobs": jobs}
