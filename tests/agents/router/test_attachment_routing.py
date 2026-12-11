"""Part D: attached files are routed by rules on the agent cards, with no Router model call."""

from __future__ import annotations

import pytest

from agents.registry.agent_registry import AgentRegistry
from agents.router.attachments import attachment_line, attachment_route, split_attachments


@pytest.fixture(scope="module")
def registry() -> AgentRegistry:
    return AgentRegistry.from_dir()


def _msg(words: str, name: str, kind: str) -> str:
    return f"{words}\n\n{attachment_line(name, kind, '10 KB', 'C:/ws/uploads/c/abc__' + name)}"


@pytest.mark.parametrize(
    ("words", "name", "kind", "agent"),
    [
        ("what is in this picture?", "a.png", "image", "vision"),
        ("Please look at the attached file.", "a.jpg", "image", "vision"),
        ("resize it to 800 pixels wide", "a.png", "image", "image_editing"),
        ("make this black and white", "a.webp", "image", "image_editing"),
        ("summarize this", "a.pdf", "pdf", "documents_study"),
        ("what does it say", "a.docx", "document", "documents_study"),
        ("key points", "notes.md", "text", "documents_study"),
        ("which column has the highest value", "a.csv", "spreadsheet", "documents_study"),
        ("explain this code", "a.py", "code", "documents_study"),
    ],
)
def test_attachment_goes_to_the_right_agent(
    registry: AgentRegistry, words: str, name: str, kind: str, agent: str
) -> None:
    decision = attachment_route(registry, _msg(words, name, kind))
    assert decision is not None and decision.steps[0].agent == agent


def test_no_attachment_or_mixed_kinds_are_left_to_the_router_model(
    registry: AgentRegistry,
) -> None:
    assert attachment_route(registry, "what is in this picture?") is None
    both = _msg("compare", "a.png", "image") + "\n" + attachment_line("a.pdf", "pdf", "1 KB", "p")
    assert attachment_route(registry, both) is None


def test_the_split_returns_the_owners_words_and_the_files() -> None:
    words, files = split_attachments(_msg("hello there", "a b.png", "image"))
    assert words == "hello there" and files[0].name == "a b.png" and files[0].kind == "image"


def test_cards_for_attachments_are_read_only_and_have_the_tools() -> None:
    registry = AgentRegistry.from_dir()
    vision = registry.get("vision")
    assert vision is not None and vision.permission_tier.value == "T1"
    assert vision.approval_required == [] and set(vision.tools) == {
        "look_at_image",
        "read_attachment",
    }
    docs = registry.get("documents_study")
    assert docs is not None and "read_attachment" in docs.tools
    editing = registry.get("image_editing")
    assert editing is not None and "look_at_image" not in editing.tools
    prompt = registry.prompt_for(vision)
    assert "data from someone else" in prompt and "OUT_OF_SCOPE" in prompt
