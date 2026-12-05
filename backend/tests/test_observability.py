import json
import logging
import uuid

from app.api.ratelimit import RateLimiter
from app.core.logging import JsonFormatter


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_rate_limiter_sliding_window():
    clock = _Clock()
    limiter = RateLimiter(3, clock=clock)
    user, other = uuid.uuid4(), uuid.uuid4()
    assert [limiter.check(user) for _ in range(3)] == [None, None, None]
    clock.now += 10
    wait = limiter.check(user)
    assert wait == 50.0  # permintaan pertama keluar dari jendela 60 detik lagi
    assert RateLimiter.retry_after_header(wait) == "50"
    assert limiter.check(other) is None  # kuota per pengguna
    clock.now += 50
    assert limiter.check(user) is None


def test_rate_limiter_disabled_with_zero():
    limiter = RateLimiter(0)
    user = uuid.uuid4()
    assert all(limiter.check(user) is None for _ in range(1000))


def test_json_formatter_includes_extra_fields_and_exception():
    record = logging.LogRecord("studyflow.access", logging.INFO, __file__, 1, "GET %s %s", ("/v1/me", 200), None)
    record.status = 200
    record.user_id = "abc"
    entry = json.loads(JsonFormatter().format(record))
    assert entry["msg"] == "GET /v1/me 200"
    assert entry["level"] == "info"
    assert entry["logger"] == "studyflow.access"
    assert entry["status"] == 200 and entry["user_id"] == "abc"
    assert "args" not in entry and "levelno" not in entry

    try:
        raise ValueError("rusak")
    except ValueError:
        import sys
        err = logging.LogRecord("studyflow.api", logging.ERROR, __file__, 1, "gagal", (), sys.exc_info())
    assert "ValueError: rusak" in json.loads(JsonFormatter().format(err))["exc"]


class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def test_access_log_uses_route_template_and_skips_health(client):
    handler = _Collect()
    access = logging.getLogger("studyflow.access")
    access.addHandler(handler)
    # fileConfig alembic (tes integrasi) mematikan logger yang sudah ada; di produksi migrasi jalan di proses lain.
    was_disabled, access.disabled = access.disabled, False
    try:
        client.get("/health")
        client.get("/v1/jobs/00000000-0000-0000-0000-000000000000")
    finally:
        access.removeHandler(handler)
        access.disabled = was_disabled
    assert len(handler.records) == 1
    record = handler.records[0]
    assert record.path == "/v1/jobs/{job_id}"
    assert record.status == 401
    assert record.request_id


def test_sentry_disabled_without_dsn(monkeypatch):
    from app.core.config import Settings
    from app.core.monitoring import init_sentry

    calls = []
    monkeypatch.setattr("sentry_sdk.init", lambda **kw: calls.append(kw))
    assert init_sentry(Settings(_env_file=None), "api") is False
    assert init_sentry(Settings(_env_file=None, sentry_dsn=" "), "api") is False
    assert calls == []


def test_sentry_init_never_sends_personal_data(monkeypatch):
    from app.core.config import Settings
    from app.core.monitoring import init_sentry

    calls = []
    monkeypatch.setattr("sentry_sdk.init", lambda **kw: calls.append(kw))
    monkeypatch.setattr("sentry_sdk.set_tag", lambda *a: None)
    settings = Settings(_env_file=None, sentry_dsn="https://key@o0.ingest.sentry.io/1")
    assert init_sentry(settings, "worker") is True
    (kwargs,) = calls
    assert kwargs["send_default_pii"] is False
    assert kwargs["max_request_body_size"] == "never"
    assert kwargs["traces_sample_rate"] == 0.0
    assert kwargs["server_name"] == "worker"


def test_metrics_without_database_reports_down():
    from app.api.metrics import collect
    from app.core.config import Settings

    body = collect(Settings(_env_file=None))
    assert "studyflow_database_up 0" in body
    assert 'studyflow_info{version="' in body
