# ruff: noqa: F811 - fixture pytest diimpor dari test_documents lalu dipakai sebagai parameter
import threading
import time
import uuid

import pytest
from sqlalchemy import text

from app.api import events
from tests.integration.test_documents import (  # noqa: F401
    ALICE,
    BOB,
    ask,
    ready_document,
    settings,
    storage,
    worker,
)

pytestmark = pytest.mark.integration


def test_thread_events_stream_reports_job_status_changes(client, auth, worker, engine, monkeypatch):
    monkeypatch.setattr(events, "HEARTBEAT_SECONDS", 0.2)
    monkeypatch.setattr(events, "MAX_STREAM_SECONDS", 3.0)
    course_id, _ = ready_document(client, auth, worker)
    thread_id, res = ask(client, auth, course_id, "Bagaimana modulus n pada RSA dihitung?")
    assert res.status_code == 202

    def finish_job_soon() -> None:
        time.sleep(0.5)
        with engine.begin() as conn:
            conn.execute(text("UPDATE ai_jobs SET status = 'running' WHERE type = 'chat_answer'"))

    threading.Thread(target=finish_job_soon).start()
    lines = []
    with client.stream("GET", f"/v1/chat/threads/{thread_id}/events", headers=auth(ALICE)) as stream:
        assert stream.status_code == 200
        assert stream.headers["content-type"].startswith("text/event-stream")
        for line in stream.iter_lines():
            lines.append(line)
            if lines.count("event: changed") >= 2:
                break
    assert lines[0] == "event: changed"  # event awal agar klien memuat ulang sekali
    assert ": ping" in lines  # heartbeat saat tidak ada perubahan


def test_thread_events_require_owner(client, auth, worker):
    course_id, _ = ready_document(client, auth, worker)
    thread_id, _ = ask(client, auth, course_id, "Apa itu RSA?")
    assert client.get(f"/v1/chat/threads/{thread_id}/events", headers=auth(BOB)).status_code == 404
    assert client.get(f"/v1/chat/threads/{uuid.uuid4()}/events", headers=auth(ALICE)).status_code == 404
    assert client.get(f"/v1/chat/threads/{thread_id}/events").status_code == 401
