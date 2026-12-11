"""2026-12-11, Part A3: low RAM. Hybrid does not refuse a request for RAM at the door (a local
agent's call checks when it runs); the owner's "When RAM is low, use the cloud model" option
(default off, own warning click) sends local calls to the cloud; a refused request can retry."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.config import BackendConfig
from backend.reliability.resources import ResourceSnapshot
from backend.reliability.service import ReliabilityService
from model.serving.cloud.budget import UsageLedger
from model.serving.cloud.dispatcher import LOW_RAM_NOTE, CloudUnavailable, ModelDispatcher
from model.serving.cloud.keys import MemoryKeyStore
from model.serving.cloud.settings import CloudSettings, CloudSettingsStore
from model.serving.types import GenerateResult, Message
from security.audit.audit_logger import AuditLogger
from tests.backend.api.test_app import AUTH, BASE_URL, TOKEN, FakeRouter
from tests.model.serving.cloud.fake_server import fake_provider, openai_reply

ACCEPTED = "2026-12-12T10:00:00+00:00"
CHAT = {"messages": [{"role": "user", "content": "hello"}]}
HI = [Message(role="user", content="hi")]


class Snap:
    def __init__(self, free_ram_mb: int) -> None:
        self.free_ram_mb = free_ram_mb

    def __call__(self) -> ResourceSnapshot:
        return ResourceSnapshot(
            free_ram_mb=self.free_ram_mb, total_ram_mb=16000, free_disk_gb=200.0,
            disk_path="C:\\", on_battery=False, battery_percent=90,
        )  # fmt: skip


class FakeModel:
    paused = False

    def pause(self) -> None: ...
    def resume(self) -> None: ...
    def status(self) -> dict[str, Any]:
        return {"up": True, "version": "x", "loaded": False, "size_mb": 0}


def _service(tmp_path: Path, snap: Snap) -> ReliabilityService:
    return ReliabilityService(
        data_dir=tmp_path / "hcwma-data",
        audit=AuditLogger(tmp_path / "audit.jsonl"),
        model=FakeModel(),  # type: ignore[arg-type]
        probes={},
        snapshot=snap,
        autostart_enabled=lambda: False,
        auto_backup=False,
    )


def _save(tmp_path: Path, **fields: Any) -> None:
    base = {"model": "cloud-m", "provider": "openai_compat", "base_url": "http://127.0.0.1:9"}
    CloudSettingsStore(tmp_path / "hcwma-data").save(
        CloudSettings.model_validate({**base, **fields})
    )


def test_local_only_low_ram_refuses_as_before(tmp_path: Path) -> None:
    service = _service(tmp_path, Snap(700))
    assert "low on resources" in (service.refusal() or "")


def test_hybrid_is_not_refused_for_ram_at_the_door(tmp_path: Path) -> None:
    _save(tmp_path, mode="hybrid", warning_accepted_at=ACCEPTED)
    service = _service(tmp_path, Snap(700))
    assert service.refusal() is None  # the Router and cloud agents need no local RAM
    assert "low on resources" in (service.local_refusal() or "")  # a local agent's call does


def test_pause_still_refuses_in_hybrid(tmp_path: Path) -> None:
    _save(tmp_path, mode="hybrid", warning_accepted_at=ACCEPTED)
    service = _service(tmp_path, Snap(4000))
    service.model.paused = True  # type: ignore[misc]
    assert "paused" in (service.refusal() or "")


def test_option_off_by_default_and_needs_the_click(tmp_path: Path) -> None:
    assert CloudSettings().low_ram_use_cloud is False
    on = CloudSettings(low_ram_use_cloud=True, model="m")
    assert on.low_ram_cloud_ready is False  # not accepted
    assert on.model_copy(update={"low_ram_accepted_at": ACCEPTED}).low_ram_cloud_ready
    assert not CloudSettings(
        low_ram_use_cloud=True, low_ram_accepted_at=ACCEPTED
    ).low_ram_cloud_ready


def test_option_on_does_not_refuse_for_low_ram(tmp_path: Path) -> None:
    _save(tmp_path, low_ram_use_cloud=True, low_ram_accepted_at=ACCEPTED)  # Local only mode
    assert _service(tmp_path, Snap(700)).refusal() is None


def _dispatcher(
    tmp_path: Path, url: str, low: bool, **fields: Any
) -> tuple[ModelDispatcher, list[int]]:
    _save(tmp_path, base_url=url, **fields)
    calls: list[int] = []

    def local(messages: list[Message], **kw: Any) -> GenerateResult:
        calls.append(1)
        return GenerateResult(text="local answer")

    d = ModelDispatcher(
        local,
        settings=CloudSettingsStore(tmp_path / "hcwma-data"),
        keys=MemoryKeyStore({"openai_compat": "test-key-not-real-0007"}),
        ledger=UsageLedger(tmp_path),
        audit=AuditLogger(tmp_path / "a2.jsonl"),
    )
    d.low_ram = lambda: low
    return d, calls


def test_low_ram_sends_a_local_call_to_the_cloud_with_a_note(tmp_path: Path) -> None:
    with fake_provider() as fake:
        fake.reply(openai_reply(text="cloud answer"))
        d, local_calls = _dispatcher(
            tmp_path, fake.url, True, low_ram_use_cloud=True, low_ram_accepted_at=ACCEPTED
        )
        result = d.generate(HI, agent="file_system")
    assert result.text == "cloud answer" and local_calls == []
    assert result.fallback_note == LOW_RAM_NOTE


def test_enough_ram_or_option_off_stays_local(tmp_path: Path) -> None:
    with fake_provider() as fake:
        d, local_calls = _dispatcher(
            tmp_path, fake.url, False, low_ram_use_cloud=True, low_ram_accepted_at=ACCEPTED
        )
        assert d.generate(HI, agent="file_system").text == "local answer"
        d2, local2 = _dispatcher(tmp_path, fake.url, True)  # option off
        assert d2.generate(HI, agent="file_system").text == "local answer"
    assert fake.requests == [] and local_calls == [1] and local2 == [1]


def test_a_failed_low_ram_cloud_call_never_falls_back_to_local(tmp_path: Path) -> None:
    d, local_calls = _dispatcher(
        tmp_path,
        "http://127.0.0.1:9",  # nothing listens
        True,
        low_ram_use_cloud=True,
        low_ram_accepted_at=ACCEPTED,
        fallback_to_local=True,
        request_timeout_s=2,
    )
    with pytest.raises(CloudUnavailable):
        d.generate(HI, agent="file_system")
    assert local_calls == []


# ---- API: Retry header and the Model page option ----


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    service = _service(tmp_path, Snap(700))
    app = create_app(FakeRouter().factory, TOKEN, BackendConfig(), reliability=service)
    with TestClient(app, base_url=BASE_URL) as c:
        yield c


def test_a_refused_chat_carries_the_retry_header(client: TestClient) -> None:
    r = client.post("/chat", json=CHAT, headers=AUTH)
    assert r.status_code == 503 and r.headers["X-HCWMA-Retry"] == "1"


def test_the_option_needs_a_model_and_its_own_warning_click(client: TestClient) -> None:
    body = {
        "mode": "local",
        "agent_overrides": {},
        "monthly_budget_usd": 0,
        "low_ram_use_cloud": True,
    }
    assert client.post("/cloud/settings", json=body, headers=AUTH).status_code == 422  # no model
    client.post("/cloud/profiles", json={"preset": "nvidia", "model": "m-1"}, headers=AUTH)
    assert client.post("/cloud/settings", json=body, headers=AUTH).status_code == 409
    ok = client.post("/cloud/settings", json={**body, "accept_low_ram_warning": True}, headers=AUTH)
    assert ok.status_code == 200
    settings = ok.json()["settings"]
    assert settings["low_ram_use_cloud"] and settings["low_ram_accepted_at"]
    assert settings["mode"] == "local"  # the option alone does not turn the cloud on
    off = client.post("/cloud/settings", json={**body, "low_ram_use_cloud": False}, headers=AUTH)
    assert off.json()["settings"]["low_ram_accepted_at"] is None
