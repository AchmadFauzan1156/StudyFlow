"""Evaluasi retrieval pada fixture yang diketahui jawabannya.

Dua mode:

- Tanpa database (`evaluate`): peringkat vektor murni di memori, untuk kalibrasi STUDYFLOW_RAG_MAX_DISTANCE.
- Dengan database (`evaluate_pipeline`, dipakai bila STUDYFLOW_DATABASE_URL diset): fixture dimasukkan ke tabel
  sungguhan dalam transaksi yang di-rollback, lalu diuji lewat `documents.retrieve` (hybrid vektor + teks
  penuh) persis seperti saat menjawab pertanyaan.

    uv run python -m app.eval.rag_eval tests/fixtures/rag_eval.json --min-hit-rate 0.8

Keluar dengan kode 1 jika hit@k di bawah ambang, ada pertanyaan relevan yang tidak mendapat konteks, atau ada
pertanyaan di luar materi yang mendapat konteks (mode database). Skor kemiripan bukan probabilitas kebenaran;
evaluasi groundedness jawaban tetap perlu dilakukan manual.
"""

import argparse
import json
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import Course, Document, DocumentChunk, DocumentVersion
from app.documents.chunking import chunk_pages
from app.domain import documents
from app.providers.base import ProviderUnavailableError
from app.providers.factory import Embedder, get_embedder


@dataclass
class EvalReport:
    hits: int
    total: int
    relevant_distances: list[float]
    out_of_scope_distances: list[float]
    # Hanya mode database: pertanyaan relevan tanpa konteks, dan pertanyaan luar materi yang mendapat konteks.
    unanswered: list[str] = field(default_factory=list)
    leaked: list[str] = field(default_factory=list)

    @property
    def hit_rate(self) -> float:
        return self.hits / self.total if self.total else 0.0


def _distance(a: list[float], b: list[float]) -> float:
    return 1.0 - sum(x * y for x, y in zip(a, b, strict=True))


def evaluate(fixture: dict, embedder: Embedder, top_k: int, chunk_words: int = 60, overlap: int = 10) -> EvalReport:
    corpus: list[tuple[str, int, list[float]]] = []  # (material, halaman awal, vektor)
    for material in fixture["materials"]:
        chunks = chunk_pages(material["pages"], chunk_words, overlap)
        vectors = embedder.embed_documents([c.text for c in chunks], material["title"])
        corpus += [(material["id"], c.page_start, v) for c, v in zip(chunks, vectors, strict=True)]

    hits, relevant = 0, []
    for q in fixture["questions"]:
        qv = embedder.embed_query(q["question"])
        ranked = sorted(corpus, key=lambda item: _distance(qv, item[2]))[:top_k]
        relevant.append(_distance(qv, ranked[0][2]))
        if any(m == q["material"] and page == q["page"] for m, page, _ in ranked):
            hits += 1
    out = []
    for question in fixture["out_of_scope"]:
        qv = embedder.embed_query(question)
        out.append(min(_distance(qv, item[2]) for item in corpus))
    return EvalReport(hits, len(fixture["questions"]), relevant, out)


def evaluate_pipeline(fixture: dict, embedder: Embedder, session: Session, top_k: int, max_distance: float,
                      chunk_words: int = 60, overlap: int = 10) -> EvalReport:
    """Menguji retrieval produksi (hybrid) pada fixture. Pemanggil bertanggung jawab me-rollback session."""
    user_id, course_id = uuid.uuid4(), uuid.uuid4()
    session.add(Course(id=course_id, user_id=user_id, version=1, name="Evaluasi RAG"))
    session.flush()
    doc_ids: dict[uuid.UUID, str] = {}
    for material in fixture["materials"]:
        doc_id, version_id = uuid.uuid4(), uuid.uuid4()
        doc_ids[doc_id] = material["id"]
        session.add(Document(id=doc_id, user_id=user_id, course_id=course_id, title=material["title"],
                             idempotency_key=f"eval:{doc_id}"))
        session.flush()
        session.add(DocumentVersion(id=version_id, document_id=doc_id, user_id=user_id, version_number=1,
                                    storage_key="eval", content_hash="eval", size_bytes=0,
                                    page_count=len(material["pages"]), status="ready"))
        session.flush()
        chunks = chunk_pages(material["pages"], chunk_words, overlap)
        vectors = embedder.embed_documents([c.text for c in chunks], material["title"])
        for chunk, vector in zip(chunks, vectors, strict=True):
            session.add(DocumentChunk(
                id=uuid.uuid4(), user_id=user_id, document_version_id=version_id, chunk_index=chunk.index,
                text=chunk.text, page_start=chunk.page_start, page_end=chunk.page_end, char_start=chunk.char_start,
                char_end=chunk.char_end, embedding_model=embedder.model, embedding=vector,
            ))
        session.get(Document, doc_id).active_version_id = version_id
    session.flush()

    def search(question: str) -> list[documents.RetrievedChunk]:
        return documents.retrieve(session, user_id, course_id, None, embedder.embed_query(question), embedder.model,
                                  top_k, max_distance, query_text=question)

    hits, relevant, unanswered = 0, [], []
    for q in fixture["questions"]:
        found = search(q["question"])
        if not found:
            unanswered.append(q["question"])
            continue
        relevant.append(min(c.distance for c in found))
        if any(doc_ids[c.document_id] == q["material"] and c.page_start <= q["page"] <= c.page_end for c in found):
            hits += 1
    leaked, out = [], []
    for question in fixture["out_of_scope"]:
        found = search(question)
        if found:
            leaked.append(question)
            out.append(min(c.distance for c in found))
    return EvalReport(hits, len(fixture["questions"]), relevant, out, unanswered, leaked)


def _run(fixture: dict, settings: Settings) -> tuple[EvalReport, str]:
    try:
        embedder = get_embedder(settings)
    except ProviderUnavailableError:
        raise SystemExit("Embedder belum dikonfigurasi (STUDYFLOW_EMBEDDING_PROVIDER)") from None
    if not settings.database_url:
        return evaluate(fixture, embedder, settings.rag_top_k), "vektor (tanpa database)"
    engine = create_engine(settings.database_url)
    try:
        with Session(engine) as session:
            try:
                return evaluate_pipeline(fixture, embedder, session, settings.rag_top_k,
                                         settings.rag_max_distance), "hybrid (database)"
            finally:
                session.rollback()
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluasi retrieval RAG pada fixture")
    parser.add_argument("fixture", nargs="?", default="tests/fixtures/rag_eval.json")
    parser.add_argument("--min-hit-rate", type=float, default=0.0)
    args = parser.parse_args(argv)
    settings = get_settings()
    report, mode = _run(json.loads(Path(args.fixture).read_text(encoding="utf-8")), settings)

    print(f"mode: {mode}")
    print(f"hit@{settings.rag_top_k}: {report.hits}/{report.total} ({report.hit_rate:.0%})")
    print("jarak terdekat pertanyaan relevan :", ", ".join(f"{d:.3f}" for d in report.relevant_distances))
    print("jarak terdekat di luar materi     :", ", ".join(f"{d:.3f}" for d in report.out_of_scope_distances))
    print(f"STUDYFLOW_RAG_MAX_DISTANCE saat ini: {settings.rag_max_distance}")
    failures = []
    if report.hit_rate < args.min_hit_rate:
        failures.append(f"hit rate {report.hit_rate:.0%} < {args.min_hit_rate:.0%}")
    failures += [f"tanpa konteks: {q}" for q in report.unanswered]
    failures += [f"konteks bocor untuk pertanyaan luar materi: {q}" for q in report.leaked]
    for failure in failures:
        print(f"GAGAL - {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
