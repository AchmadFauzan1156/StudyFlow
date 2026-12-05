import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.db.models import AIJob, Summary, SyncMutation
from app.domain import maintenance


@pytest.fixture
def factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


def _job(user_id: uuid.UUID, status: str, type_: str = "summary") -> AIJob:
    return AIJob(id=uuid.uuid4(), user_id=user_id, type=type_, source_type="note", source_id=uuid.uuid4(),
                 source_version=1, params={}, idempotency_key=uuid.uuid4().hex, status=status, attempts=1,
                 quota_day=datetime.now(UTC).date())


def test_purge_removes_only_expired_unreferenced_rows(factory, engine):
    user = uuid.uuid4()
    old_failed, old_index, old_with_summary, old_running, recent_failed = (
        _job(user, "failed"), _job(user, "succeeded", "index_document"), _job(user, "succeeded"),
        _job(user, "running"), _job(user, "failed"),
    )
    with factory() as s:
        s.add_all([old_failed, old_index, old_with_summary, old_running, recent_failed])
        s.flush()
        s.add(Summary(id=uuid.uuid4(), user_id=user, job_id=old_with_summary.id, source_type="note",
                      source_id=uuid.uuid4(), source_version=1, content="x", model_id="m", prompt_version="p",
                      is_demo=False))
        old_mut, new_mut = uuid.uuid4(), uuid.uuid4()
        s.add_all([SyncMutation(user_id=user, mutation_id=m, payload_hash="h", result={}) for m in (old_mut, new_mut)])
        s.commit()
    with engine.begin() as conn:
        conn.execute(text("UPDATE ai_jobs SET updated_at = now() - interval '31 days' WHERE id = ANY(:ids)"),
                     {"ids": [old_failed.id, old_index.id, old_with_summary.id, old_running.id]})
        conn.execute(text("UPDATE sync_mutations SET created_at = now() - interval '91 days' WHERE mutation_id = :m"),
                     {"m": old_mut})

    with factory() as s:
        removed = maintenance.purge_expired(s, mutation_retention_days=90, job_retention_days=30)
    assert removed == {"sync_mutations": 1, "ai_jobs": 2}

    with engine.connect() as conn:
        jobs = set(conn.execute(text("SELECT id FROM ai_jobs")).scalars())
        muts = set(conn.execute(text("SELECT mutation_id FROM sync_mutations")).scalars())
    assert jobs == {old_with_summary.id, old_running.id, recent_failed.id}
    assert muts == {new_mut}


def test_rate_limit_returns_429_with_retry_after(settings, monkeypatch, auth):
    from fastapi.testclient import TestClient

    from app.core.config import get_settings
    from app.main import create_app

    limited = settings.model_copy(update={"rate_limit_per_minute": 2})
    monkeypatch.setattr("app.main.get_settings", lambda: limited)
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: limited
    client = TestClient(app, raise_server_exceptions=False)
    headers = auth(uuid.uuid4())
    assert [client.get("/v1/me", headers=headers).status_code for _ in range(2)] == [200, 200]
    res = client.get("/v1/me", headers=headers)
    assert res.status_code == 429
    assert res.json()["code"] == "rate_limited"
    assert 1 <= int(res.headers["Retry-After"]) <= 60
    assert client.get("/v1/me", headers=auth(uuid.uuid4())).status_code == 200


def test_metrics_report_jobs_quota_and_queue_age(settings, factory, engine):
    from fastapi.testclient import TestClient

    from app.core.config import get_settings
    from app.db.models import AIUsageDaily
    from app.main import create_app

    user = uuid.uuid4()
    with factory() as s:
        s.add_all([_job(user, "queued", "chat_answer"), _job(user, "failed")])
        day = datetime.now(UTC).date()
        s.add_all([AIUsageDaily(scope="global", day=day, count=7), AIUsageDaily(scope="global:idx", day=day, count=2),
                   AIUsageDaily(scope=str(user), day=day, count=7), AIUsageDaily(scope=f"idx:{user}", day=day, count=2),
                   AIUsageDaily(scope=str(uuid.uuid4()), day=day, count=0)])
        s.commit()
    with engine.begin() as conn:
        conn.execute(text("UPDATE ai_jobs SET run_after = now() - interval '120 seconds' WHERE status = 'queued'"))
        conn.execute(text("UPDATE ai_jobs SET error_code = 'provider_timeout' WHERE status = 'failed'"))

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    res = TestClient(app).get("/metrics")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/plain")
    lines = res.text.splitlines()
    assert "studyflow_database_up 1" in lines
    assert any(l.startswith('studyflow_ai_jobs{type="chat_answer",status="queued"} ') for l in lines)
    assert 'studyflow_ai_jobs_failed_24h{type="summary",error_code="provider_timeout"} 1' in lines
    assert 'studyflow_ai_quota_used{kind="generate"} 7' in lines
    assert 'studyflow_ai_quota_used{kind="index"} 2' in lines
    assert "studyflow_ai_active_users_today 1" in lines
    age = next(float(l.split()[-1]) for l in lines if l.startswith("studyflow_ai_queue_oldest_seconds "))
    assert 115 <= age < 600
