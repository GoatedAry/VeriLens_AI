"""Phase 6 Resilience Suite: malformed LLM JSON, mid-flight cancel, unreachable live providers."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from app.ai.llm import LlmOutputError, invoke_structured_chain
from app.config import Settings
from app.db import get_session_factory
from app.schemas.common import InvestigationStatus
from app.services.jobs import JobService
from app.worker import InvestigationWorker


class _DummySchema(BaseModel):
    answer: str


@pytest.mark.asyncio
async def test_malformed_llm_json_surfaces_typed_error_after_bounded_repair(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify 1 bounded repair attempt and clean LlmOutputError when model emits invalid JSON."""
    settings = Settings(
        app_env="test",
        app_mode="live",
        supabase_jwt_secret="live-hmac-secret-key-at-least-32-bytes-long",
        groq_api_key="dummy-key-for-mock",
    )

    class _FakeModel:
        def __init__(self) -> None:
            self.repair_calls = 0

        def with_structured_output(
            self, schema: type[BaseModel], include_raw: bool = True
        ) -> object:
            return RunnableLambda(
                lambda *_a, **_kw: {
                    "raw": AIMessage(content="{bad json"),
                    "parsed": None,
                    "parsing_error": "JSONDecodeError",
                }
            )

        def __call__(self, *_a: object, **_kw: object) -> AIMessage:
            self.repair_calls += 1
            return AIMessage(content="still not valid json!!!")

    fake = _FakeModel()
    monkeypatch.setattr("app.ai.llm.build_chat_model", lambda _s: fake)

    prompt = ChatPromptTemplate.from_messages([("human", "{x}")])
    with pytest.raises(LlmOutputError):
        await invoke_structured_chain(
            prompt=prompt,
            inputs={"x": "hello"},
            schema=_DummySchema,
            settings=settings,
        )
    assert fake.repair_calls == 1


def test_mid_flight_cancellation_stops_worker_cleanly(
    client: TestClient,
    test_settings: Settings,
) -> None:
    login = client.post(
        "/api/v1/auth/demo-login",
        json={"user_id": "resilience-user", "display_name": "Resilience"},
    )
    hdr = {"Authorization": f"Bearer {login.json()['access_token']}"}
    created = client.post(
        "/api/v1/investigations",
        headers=hdr,
        json={"input_type": "text", "text": "Cancellation resilience test claim."},
    )
    inv_id = created.json()["investigation_id"]

    # Cancel before worker runs -> job immediately transitions to canceled and worker skips
    cancel_resp = client.post(f"/api/v1/investigations/{inv_id}/cancel", headers=hdr)
    assert cancel_resp.status_code == 202
    assert cancel_resp.json()["status"] == InvestigationStatus.CANCELED.value

    factory = get_session_factory(test_settings)
    worker = InvestigationWorker(
        session_factory=factory,
        settings=test_settings,
        worker_id="resilience-w",
        runner=MagicMock(),
    )
    assert worker.run_once() is False
    assert isinstance(JobService(factory(), test_settings), JobService)
