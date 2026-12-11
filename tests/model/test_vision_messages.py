"""Part D: pictures in model messages: local vision swap, and the three cloud shapes."""

from __future__ import annotations

from typing import Any

import pytest

from model.serving import Message
from model.serving.cloud.providers import _anthropic_messages, _gemini_contents, _openai_messages
from model.serving.config import load_model_config
from model.serving.ollama_backend import OllamaBackend, _to_ollama

URI = "data:image/jpeg;base64,QUJD"


def _msgs() -> list[Message]:
    return [
        Message(role="system", content="s"),
        Message(role="user", content="what is this?", images=[URI]),
    ]


def test_ollama_gets_raw_base64() -> None:
    assert _to_ollama(_msgs()[1])["images"] == ["QUJD"]
    assert "images" not in _to_ollama(Message(role="user", content="hi"))


def test_openai_shape() -> None:
    user = _openai_messages(_msgs())[1]
    assert user["content"][0] == {"type": "text", "text": "what is this?"}
    assert user["content"][1] == {"type": "image_url", "image_url": {"url": URI}}


def test_anthropic_shape() -> None:
    _, out = _anthropic_messages(_msgs())
    block = out[0]["content"][1]
    assert block["type"] == "image" and block["source"] == {
        "type": "base64",
        "media_type": "image/jpeg",
        "data": "QUJD",
    }


def test_gemini_shape() -> None:
    _, out = _gemini_contents(_msgs())
    assert out[0]["parts"][1] == {"inlineData": {"mimeType": "image/jpeg", "data": "QUJD"}}


def test_local_vision_call_swaps_models_and_frees_the_vision_model() -> None:
    config = load_model_config()
    assert config.vision_model and config.vision_model != config.ollama_model
    seen: dict[str, Any] = {}

    backend = OllamaBackend(config)
    unloaded: list[bool] = []
    backend.unload = lambda: unloaded.append(True)  # type: ignore[method-assign]

    def fake_post(path: str, payload: dict[str, Any]) -> Any:
        seen.update(payload)
        yield {"message": {"content": "a cat"}, "done": True}

    backend._post_lines = fake_post  # type: ignore[method-assign]
    result = backend.generate(_msgs())
    assert result.text == "a cat" and result.model == config.vision_model
    assert unloaded == [True]  # the text model is unloaded first
    assert seen["model"] == config.vision_model and seen["keep_alive"] == "0"
    assert seen["messages"][1]["images"] == ["QUJD"]


def test_text_calls_keep_the_text_model() -> None:
    config = load_model_config()
    seen: dict[str, Any] = {}
    backend = OllamaBackend(config)
    backend.unload = lambda: pytest.fail("must not unload for text")  # type: ignore[method-assign]

    def fake_post(path: str, payload: dict[str, Any]) -> Any:
        seen.update(payload)
        yield {"message": {"content": "hi"}, "done": True}

    backend._post_lines = fake_post  # type: ignore[method-assign]
    backend.generate([Message(role="user", content="hello")])
    assert seen["model"] == config.ollama_model and seen["keep_alive"] == config.keep_alive


def test_no_vision_model_configured_is_an_honest_error() -> None:
    config = load_model_config().model_copy(update={"vision_model": ""})
    with pytest.raises(RuntimeError, match="no local vision model"):
        OllamaBackend(config).generate(_msgs())
