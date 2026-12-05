# ruff: noqa: F811 - fixture pytest diimpor dari test_documents lalu dipakai sebagai parameter
import uuid

import pytest
from sqlalchemy.orm import sessionmaker

from app.core.config import AppEnv
from app.domain import documents
from app.providers.fake import FakeEmbedder, FakeProvider
from tests.integration.test_documents import (  # noqa: F401
    ALICE,
    ask,
    process_all,
    ready_document,
    settings,
    storage,
    worker,
)

pytestmark = pytest.mark.integration


def _retrieve(engine, course_id, question, max_distance, user=ALICE):
    embedder = FakeEmbedder(AppEnv.TEST, 768)
    with sessionmaker(bind=engine)() as session:
        return documents.retrieve(session, user, course_id, None, embedder.embed_query(question), embedder.model,
                                  top_k=3, max_distance=max_distance, query_text=question)


def test_exact_term_is_found_even_when_vector_distance_is_too_far(client, auth, worker, engine):
    course_id, _ = ready_document(client, auth, worker)
    # Ambang vektor mustahil dipenuhi: yang tersisa hanya jalur kata kunci.
    hits = _retrieve(engine, course_id, "Jelaskan tentang RSA", max_distance=-1.0)
    assert hits and all("RSA" in h.text for h in hits)
    assert _retrieve(engine, course_id, "Siapa pemenang piala dunia?", max_distance=-1.0) == []


def test_single_common_word_is_not_enough_for_long_questions(client, auth, worker, engine):
    course_id, _ = ready_document(client, auth, worker)
    # Hanya "kunci" yang ada di materi; tiga kata kunci lain tidak, jadi tidak cukup relevan.
    assert _retrieve(engine, course_id, "kunci rumah hilang dimana sepeda", max_distance=-1.0) == []


def test_vector_and_keyword_results_are_fused_without_duplicates(client, auth, worker, engine):
    course_id, _ = ready_document(client, auth, worker)
    hits = _retrieve(engine, course_id, "Bagaimana modulus n pada RSA dihitung?", max_distance=0.9)
    assert len(hits) == len({h.chunk_id for h in hits}) <= 3
    assert "modulus" in hits[0].text.lower()


class RecordingProvider(FakeProvider):
    def __init__(self) -> None:
        super().__init__(AppEnv.TEST)
        self.questions: list[str] = []

    def answer(self, question, contexts):
        self.questions.append(question)
        return super().answer(question, contexts)


def test_short_follow_up_uses_previous_question(client, auth, worker, engine):
    course_id, _ = ready_document(client, auth, worker)
    provider = RecordingProvider()
    thread_id, _ = ask(client, auth, course_id, "Bagaimana modulus n pada RSA dihitung?")
    process_all(worker(provider))
    client.post(f"/v1/chat/threads/{thread_id}/messages",
                headers=auth(ALICE) | {"Idempotency-Key": uuid.uuid4().hex}, json={"content": "lalu keamanannya?"})
    process_all(worker(provider))
    assert provider.questions[-1].startswith("lalu keamanannya?")
    assert "Bagaimana modulus n pada RSA dihitung?" in provider.questions[-1]
