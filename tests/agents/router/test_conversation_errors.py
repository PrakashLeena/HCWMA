"""Owner bug report 2026-12-11: "install this skill x.skill" was met with a question (83 s), a
refusal for low RAM, then a 4-call, 241 s run that ended "I cannot install skill files".

- a task no agent can do is answered at once (rules on the Router card),
- a question stays pending through a refusal, so the next "yes" continues the same request,
- a bare "yes" with nothing pending is never routed,
- an agent that sees its tools cannot do the task stops in one step.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import anyio
import pytest

from agents.router.router import RouterReply
from agents.runtime.agent_runtime import OUT_OF_SCOPE
from agents.runtime.model_lock import ModelBusy
from integrations.registry.capability_catalog import default_catalog
from model.serving import GenerateResult, Message
from tests.agents.harness import ScriptedModel, Stack, route, say, stack

SKILL = r"install this skill C:\Users\me\Downloads\pdf-tools.skill"


def _once(tmp: Path, model: ScriptedModel, *turns: str) -> tuple[RouterReply, Stack]:
    conversation = [
        Message(role="user" if i % 2 == 0 else "assistant", content=t) for i, t in enumerate(turns)
    ]

    async def go() -> tuple[RouterReply, Stack]:
        async with stack(tmp, model, catalog=default_catalog()) as s:
            return await s.router.handle(conversation), s

    return anyio.run(go)


@pytest.mark.parametrize(
    "text",
    [
        SKILL,
        "please install the .skill file I downloaded",
        "install the software from my downloads",
        "can you install a driver for my printer",
        "uninstall this program",
    ],
)
def test_unsupported_tasks_are_answered_at_once(tmp_path: Path, text: str) -> None:
    model = ScriptedModel()  # no model call is allowed
    reply, s = _once(tmp_path, model, text)
    assert reply.action == "answer" and reply.status == "done"
    assert reply.reply.startswith("HCWMA can't do that: ")
    assert "?" not in reply.reply  # no clarifying question
    assert model.calls == [] and reply.agents == [] and reply.tool_calls == 0


def test_a_normal_request_is_not_taken_for_unsupported(tmp_path: Path) -> None:
    model = ScriptedModel(
        router=route(steps=[{"agent": "echo", "goal": "echo hi"}]), agent=say("hi")
    )
    reply, _ = _once(tmp_path, model, "echo hi")
    assert reply.action == "delegate"


def _script(*items: Any) -> Any:
    queue = list(items)

    def run(_m: list[Message], _k: dict[str, Any]) -> GenerateResult:
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return GenerateResult(text=json.dumps(item))

    return run


def test_a_question_stays_pending_through_a_refusal(tmp_path: Path) -> None:
    question = "Do you want me to go ahead with that?"
    original = "sort out the sam@example.com situation"
    model = ScriptedModel(
        router=_script(
            {"action": "clarify", "confidence": 0.9, "question": question},
            ModelBusy(),  # the first "yes" is refused (low RAM, busy, a cloud error ...)
            {"action": "delegate", "confidence": 0.9, "steps": [{"agent": "echo", "goal": "go"}]},
        ),
        agent=say("Done."),
    )

    async def go() -> list[RouterReply]:
        async with stack(tmp_path, model, catalog=default_catalog()) as s:
            first = await s.router.handle([Message(role="user", content=original)])
            history = [
                Message(role="user", content=original),
                Message(role="assistant", content=first.reply),
                Message(role="user", content="yes"),
            ]
            with pytest.raises(ModelBusy):
                await s.router.handle(history)  # refused: the question must stay pending
            second = await s.router.handle(history)  # the owner says "yes" again
            return [first, second]

    first, second = anyio.run(go)
    assert first.action == "clarify"
    assert second.action == "delegate" and second.agents == ["echo"]
    # the retried "yes" continued the ORIGINAL request, not a lone "yes"
    routing_prompts = [c.messages[-1].content for c in model.calls if c.is_router]
    assert original in routing_prompts[-1] and question in routing_prompts[-1]


def test_an_agent_outside_its_tools_stops_in_one_step(tmp_path: Path) -> None:
    model = ScriptedModel(
        router=route(steps=[{"agent": "echo", "goal": "do something odd"}]),
        agent=say("OUT_OF_SCOPE: the echo agent can only repeat text and tell the time"),
    )
    reply, _ = _once(tmp_path, model, "do something odd with echo")
    assert reply.status == "failed" and reply.stopped_by == OUT_OF_SCOPE
    assert reply.reply == (
        "HCWMA can't do that: the echo agent can only repeat text and tell the time."
    )
    assert len(model.agent_calls()) == 1 and reply.tool_calls == 0
