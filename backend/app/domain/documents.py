"""Dokumen PDF dan tanya materi (RAG).

Setiap query dibatasi user_id pemilik, termasuk pencarian vektor. Hanya versi dokumen yang aktif dan
dokumen yang belum dihapus yang dapat diambil.
"""

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.core.config import Settings
from app.db.models import (
    AIJob,
    ChatMessage,
    ChatThread,
    Course,
    Document,
    DocumentChunk,
    DocumentPage,
    DocumentVersion,
)
from app.documents.chunking import Chunk
from app.documents.pdf import ExtractedPdf, PdfRejected, inspect_pdf
from app.documents.storage import BlobStorage
from app.domain import ai

NO_ANSWER_TEXT = (
    "Materi di mata kuliah ini belum memuat jawaban untuk pertanyaan tersebut. "
    "Coba perjelas pertanyaan atau unggah materi yang relevan."
)


def _owned_course(session: Session, user_id: uuid.UUID, course_id: uuid.UUID) -> Course:
    course = session.get(Course, course_id)
    if course is None or course.user_id != user_id or course.deleted_at is not None:
        raise ApiError(404, "not_found", "Mata kuliah tidak ditemukan. Sinkronkan dulu jika baru dibuat.")
    return course


def owned_document(session: Session, user_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    doc = session.get(Document, document_id)
    if doc is None or doc.user_id != user_id or doc.deleted_at is not None:
        raise ApiError(404, "not_found", "Dokumen tidak ditemukan")
    return doc


# ---------- Unggah ----------


def upload(session: Session, storage: BlobStorage, settings: Settings, user_id: uuid.UUID, course_id: uuid.UUID,
           title: str, data: bytes, idempotency_key: str) -> tuple[Document, DocumentVersion, AIJob]:
    existing = session.scalars(
        select(Document).where(Document.user_id == user_id, Document.idempotency_key == idempotency_key)
    ).one_or_none()
    if existing is not None:
        return _existing_upload(session, existing)

    _owned_course(session, user_id, course_id)
    try:
        info = inspect_pdf(data, settings.document_max_bytes, settings.document_max_pages)
    except PdfRejected as exc:
        raise ApiError(exc.status, exc.code, exc.message) from None

    today = ai.utc_today()
    ai.reserve_indexing(session, settings, user_id, today)

    document_id, version_id = uuid.uuid4(), uuid.uuid4()
    # Key acak dengan prefix pemilik; tidak memuat nama berkas asli.
    storage_key = f"{user_id}/{document_id}/{version_id}.pdf"
    doc = Document(id=document_id, user_id=user_id, course_id=course_id, title=title.strip()[:200] or "Dokumen",
                   idempotency_key=idempotency_key)
    version = DocumentVersion(
        id=version_id, document_id=document_id, user_id=user_id, version_number=1, storage_key=storage_key,
        content_hash=hashlib.sha256(data).hexdigest(), size_bytes=len(data), page_count=info.page_count,
        status="queued", warnings=[],
    )
    job = AIJob(
        id=uuid.uuid4(), user_id=user_id, type="index_document", source_type="document", source_id=version_id,
        source_version=1, params={"quota_scopes": ai.index_scopes(user_id)},
        idempotency_key=f"index:{version_id}", status="queued", attempts=0, quota_day=today,
    )
    session.add(doc)
    session.flush()
    session.add(version)
    session.flush()
    session.add(job)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        existing = session.scalars(
            select(Document).where(Document.user_id == user_id, Document.idempotency_key == idempotency_key)
        ).one()
        return _existing_upload(session, existing)
    # Berkas disimpan sebelum commit; jika commit gagal, berkas yatim dibersihkan oleh job cleanup berikutnya.
    storage.put(storage_key, data, "application/pdf")
    session.commit()
    return doc, version, job


def _existing_upload(session: Session, doc: Document) -> tuple[Document, DocumentVersion, AIJob]:
    version = session.scalars(
        select(DocumentVersion).where(DocumentVersion.document_id == doc.id).order_by(DocumentVersion.version_number)
    ).first()
    job = session.scalars(select(AIJob).where(AIJob.user_id == doc.user_id, AIJob.source_id == version.id)).first()
    return doc, version, job


def latest_version(session: Session, doc: Document) -> DocumentVersion:
    return session.scalars(
        select(DocumentVersion).where(DocumentVersion.document_id == doc.id, DocumentVersion.user_id == doc.user_id)
        .order_by(DocumentVersion.version_number.desc())
    ).first()


def latest_versions(session: Session, user_id: uuid.UUID,
                    document_ids: list[uuid.UUID]) -> dict[uuid.UUID, DocumentVersion]:
    """Versi terbaru banyak dokumen dalam satu query (DISTINCT ON), menggantikan satu query per dokumen."""
    if not document_ids:
        return {}
    rows = session.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.user_id == user_id, DocumentVersion.document_id.in_(document_ids))
        .order_by(DocumentVersion.document_id, DocumentVersion.version_number.desc())
        .ext(distinct_on(DocumentVersion.document_id))
    ).all()
    return {v.document_id: v for v in rows}


# ---------- Hapus ----------


def delete_document(session: Session, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
    doc = owned_document(session, user_id, document_id)
    now = datetime.now(UTC)
    doc.deleted_at = now
    doc.active_version_id = None
    version_ids = session.scalars(select(DocumentVersion.id).where(DocumentVersion.document_id == doc.id)).all()
    # Batalkan job indexing yang belum berjalan; job yang sedang berjalan tidak akan mempublikasikan hasil.
    session.execute(
        update(AIJob).where(AIJob.user_id == user_id, AIJob.source_id.in_(version_ids), AIJob.status == "queued")
        .values(status="failed", error_code="source_deleted", updated_at=now)
    )
    session.add(AIJob(
        id=uuid.uuid4(), user_id=user_id, type="cleanup_document", source_type="document", source_id=doc.id,
        source_version=0, params={"quota_scopes": []}, idempotency_key=f"cleanup:{doc.id}", status="queued",
        attempts=0, quota_day=ai.utc_today(),
    ))
    session.commit()


def cleanup_document(session: Session, storage: BlobStorage, document_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Idempotent: aman diulang jika sebelumnya gagal di tengah jalan."""
    versions = session.scalars(
        select(DocumentVersion).where(DocumentVersion.document_id == document_id, DocumentVersion.user_id == user_id)
    ).all()
    for version in versions:
        storage.delete(version.storage_key)
        session.execute(delete(DocumentChunk).where(DocumentChunk.document_version_id == version.id))
        session.execute(delete(DocumentPage).where(DocumentPage.version_id == version.id))
        if version.status in ("queued", "processing"):
            version.status = "failed"
            version.error_code = "source_deleted"


# ---------- Publikasi hasil indexing ----------


def publish_index(session: Session, version: DocumentVersion, extracted: ExtractedPdf, chunks: list[Chunk],
                  vectors: list[list[float]], embedding_model: str) -> bool:
    """Menulis halaman dan potongan lalu mengaktifkan versi secara atomik. False jika dokumen sudah dihapus."""
    doc = session.get(Document, version.document_id, with_for_update=True)
    if doc is None or doc.deleted_at is not None:
        return False
    session.execute(delete(DocumentChunk).where(DocumentChunk.document_version_id == version.id))
    session.execute(delete(DocumentPage).where(DocumentPage.version_id == version.id))
    for number, text in enumerate(extracted.pages, start=1):
        session.add(DocumentPage(version_id=version.id, page_number=number, user_id=version.user_id, text=text))
    for chunk, vector in zip(chunks, vectors, strict=True):
        session.add(DocumentChunk(
            id=uuid.uuid4(), user_id=version.user_id, document_version_id=version.id, chunk_index=chunk.index,
            text=chunk.text, page_start=chunk.page_start, page_end=chunk.page_end, char_start=chunk.char_start,
            char_end=chunk.char_end, embedding_model=embedding_model, embedding=vector,
        ))
    version.status = "ready"
    version.error_code = None
    version.warnings = extracted.warnings
    version.embedding_model = embedding_model
    version.ready_at = datetime.now(UTC)
    doc.active_version_id = version.id
    return True


# ---------- Retrieval ----------


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    page_start: int
    page_end: int
    text: str
    distance: float


# Kata umum pertanyaan berbahasa Indonesia; tanpa ini hampir semua potongan cocok secara kata kunci.
_STOPWORDS = frozenset({
    "ada", "adalah", "agar", "akan", "antara", "apa", "apakah", "atau", "bagaimana", "bagi", "bahwa", "banyak",
    "beberapa", "belum", "berapa", "bisa", "dalam", "dan", "dari", "dengan", "di", "dia", "ini", "itu", "jadi",
    "jelaskan", "juga", "kalau", "kami", "kamu", "kapan", "karena", "ke", "kenapa", "ketika", "lagi", "lain",
    "maksud", "mana", "masih", "mengapa", "menurut", "mereka", "misalnya", "nya", "oleh", "pada", "para", "saja",
    "sama", "saya", "sebagai", "sebutkan", "secara", "sedang", "sehingga", "seperti", "siapa", "suatu", "sudah",
    "tentang", "tersebut", "untuk", "yaitu", "yang", "the", "a", "an", "and", "or", "of", "to", "in", "on", "for",
    "is", "are", "what", "how", "why", "which", "with",
})
_TERM = re.compile(r"[^\W_]+")
# Konstanta RRF standar: meredam dominasi peringkat teratas dari satu daftar.
RRF_K = 60
CANDIDATE_FACTOR = 4
MAX_QUERY_TERMS = 12


def query_terms(text: str) -> list[str]:
    """Kata kunci bermakna dari pertanyaan (huruf kecil, tanpa kata umum, unik, urutan dipertahankan)."""
    terms = []
    for token in _TERM.findall(text.lower()):
        if token in _STOPWORDS or (len(token) < 3 and not any(ch.isdigit() for ch in token)):
            continue
        if token not in terms:
            terms.append(token)
    return terms[:MAX_QUERY_TERMS]


def _required_matches(terms: list[str]) -> int:
    # Satu-dua kata kunci: cukup satu cocok. Lebih banyak: minimal dua, agar satu kata umum tidak cukup.
    return 1 if len(terms) <= 2 else 2


def retrieve(session: Session, user_id: uuid.UUID, course_id: uuid.UUID, document_id: uuid.UUID | None,
             query_vector: list[float], embedding_model: str, top_k: int, max_distance: float,
             query_text: str | None = None) -> list[RetrievedChunk]:
    """Pencarian hybrid: vektor (makna) + teks penuh (istilah persis), digabung dengan Reciprocal Rank Fusion.

    Potongan hanya lolos jika relevan menurut salah satu cara: jarak vektor <= max_distance, atau memuat cukup
    kata kunci pertanyaan. Tanpa keduanya hasil kosong, sehingga pertanyaan di luar materi tetap dijawab jujur.
    """
    candidates = top_k * CANDIDATE_FACTOR
    distance = DocumentChunk.embedding.cosine_distance(query_vector).label("distance")
    base = (
        select(DocumentChunk, Document.id, Document.title, distance)
        .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            DocumentChunk.user_id == user_id,
            DocumentVersion.user_id == user_id,
            Document.user_id == user_id,
            Document.course_id == course_id,
            Document.deleted_at.is_(None),
            Document.active_version_id == DocumentVersion.id,
            DocumentChunk.embedding_model == embedding_model,
        )
    )
    if document_id is not None:
        base = base.where(Document.id == document_id)

    rows: dict[uuid.UUID, RetrievedChunk] = {}
    scores: dict[uuid.UUID, float] = {}
    eligible: set[uuid.UUID] = set()

    def collect(stmt, is_eligible) -> None:
        for rank, (chunk, doc_id, title, dist) in enumerate(session.execute(stmt).all()):
            item = RetrievedChunk(chunk.id, doc_id, title, chunk.page_start, chunk.page_end, chunk.text, float(dist))
            rows[chunk.id] = item
            scores[chunk.id] = scores.get(chunk.id, 0.0) + 1.0 / (RRF_K + rank + 1)
            if is_eligible(item):
                eligible.add(chunk.id)

    collect(base.order_by(distance).limit(candidates), lambda item: item.distance <= max_distance)

    terms = query_terms(query_text or "")
    if terms:
        tsquery = func.to_tsquery("simple", " | ".join(terms))
        rank = func.ts_rank_cd(DocumentChunk.search_tsv, tsquery)
        keyword_stmt = (
            base.where(DocumentChunk.search_tsv.op("@@")(tsquery)).order_by(rank.desc()).limit(candidates)
        )
        needed = _required_matches(terms)
        term_set = set(terms)

        def lexically_relevant(item: RetrievedChunk) -> bool:
            return len(term_set & set(_TERM.findall(item.text.lower()))) >= needed

        collect(keyword_stmt, lexically_relevant)

    ranked = sorted(eligible, key=lambda chunk_id: (-scores[chunk_id], rows[chunk_id].distance))
    return [rows[chunk_id] for chunk_id in ranked[:top_k]]


# Pertanyaan sependek ini di thread yang sudah berjalan dianggap lanjutan ("kalau yang kedua?").
FOLLOW_UP_MAX_WORDS = 8


def contextual_query(previous_question: str | None, question: str) -> str | None:
    """Penulisan ulang berbasis aturan untuk pertanyaan lanjutan: gabungkan dengan pertanyaan sebelumnya.

    Tanpa panggilan model tambahan, jadi tidak memakan kuota AI harian. None = pertanyaan berdiri sendiri.
    """
    if not previous_question or len(question.split()) > FOLLOW_UP_MAX_WORDS:
        return None
    return f"{previous_question.strip()} {question.strip()}"


def source_ref(chunk: RetrievedChunk) -> dict:
    """Metadata sumber dipetakan server dari database, bukan dari teks model."""
    return {
        "chunk_id": str(chunk.chunk_id),
        "document_id": str(chunk.document_id),
        "document_title": chunk.document_title,
        "page_start": chunk.page_start,
        "page_end": chunk.page_end,
        "excerpt": chunk.text[:300],
    }


# ---------- Tanya materi ----------


def get_or_create_thread(session: Session, user_id: uuid.UUID, course_id: uuid.UUID,
                         document_id: uuid.UUID | None) -> ChatThread:
    _owned_course(session, user_id, course_id)
    if document_id is not None:
        doc = owned_document(session, user_id, document_id)
        if doc.course_id != course_id:
            raise ApiError(422, "invalid_input", "Dokumen bukan bagian dari mata kuliah ini")
    thread = session.scalars(
        select(ChatThread).where(ChatThread.user_id == user_id, ChatThread.course_id == course_id,
                                 ChatThread.document_id.is_(None) if document_id is None
                                 else ChatThread.document_id == document_id)
    ).first()
    if thread is None:
        thread = ChatThread(id=uuid.uuid4(), user_id=user_id, course_id=course_id, document_id=document_id)
        session.add(thread)
        session.commit()
    return thread


def owned_thread(session: Session, user_id: uuid.UUID, thread_id: uuid.UUID) -> ChatThread:
    thread = session.get(ChatThread, thread_id)
    if thread is None or thread.user_id != user_id:
        raise ApiError(404, "not_found", "Percakapan tidak ditemukan")
    return thread


def ask(session: Session, settings: Settings, user_id: uuid.UUID, thread_id: uuid.UUID, question: str,
        idempotency_key: str) -> tuple[ChatMessage, AIJob]:
    thread = owned_thread(session, user_id, thread_id)
    existing = session.scalars(
        select(ChatMessage).where(ChatMessage.user_id == user_id, ChatMessage.idempotency_key == idempotency_key)
    ).one_or_none()
    if existing is not None:
        if existing.thread_id != thread.id or existing.content != question.strip():
            raise ApiError(409, "idempotency_key_reused", "Idempotency-Key sudah dipakai untuk permintaan lain")
        return existing, session.get(AIJob, existing.job_id)

    today = ai.utc_today()
    ai.reserve_generative(session, settings, user_id, today)
    message = ChatMessage(id=uuid.uuid4(), thread_id=thread.id, user_id=user_id, role="user",
                          content=question.strip(), idempotency_key=idempotency_key)
    job = AIJob(
        id=uuid.uuid4(), user_id=user_id, type="chat_answer", source_type="thread", source_id=thread.id,
        source_version=0, params={"message_id": str(message.id)}, idempotency_key=f"chat:{message.id}",
        status="queued", attempts=0, quota_day=today,
    )
    message.job_id = job.id
    session.add(job)
    session.flush()
    session.add(message)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = session.scalars(
            select(ChatMessage).where(ChatMessage.user_id == user_id, ChatMessage.idempotency_key == idempotency_key)
        ).one()
        return existing, session.get(AIJob, existing.job_id)
    return message, job
