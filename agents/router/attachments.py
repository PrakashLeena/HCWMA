"""Attached files as the Router sees them (Part D of docs/NEXT_FEATURES.md).

The page sends the owner's words plus the ids of files already uploaded. The backend adds one
line per file to the message: `[Attached file: <name> | <kind> | <size> | <path>]`. That is all
the Router and the agents are told about a file up front: its name, type, size and where
HCWMA's own copy is. The content is read later, by a tool, and is data (rule 13).

The routing rule lives on the agent cards (`attachment_route`), not in Router code (rule 4).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from agents.registry.agent_registry import AgentRegistry
from agents.registry.card import AgentCard
from agents.router.classifier import RouteStep, RoutingDecision

LINE = re.compile(
    r"^\[Attached file: (?P<name>[^|\]\r\n]{1,120}) \| (?P<kind>[a-z]+) \| "
    r"(?P<size>[^|\]\r\n]{1,20}) \| (?P<path>[^\]\r\n]{1,500})\]$",
    re.MULTILINE,
)
MAX_GOAL = 500


@dataclass(frozen=True)
class AttachedFile:
    name: str
    kind: str
    size: str
    path: str

    @property
    def line(self) -> str:
        return f"[Attached file: {self.name} | {self.kind} | {self.size} | {self.path}]"


def attachment_line(name: str, kind: str, size: str, path: str) -> str:
    return AttachedFile(name, kind, size, path).line


def split_attachments(message: str) -> tuple[str, list[AttachedFile]]:
    """The owner's own words, and the files named in the added lines."""
    files = [
        AttachedFile(m["name"], m["kind"], m["size"], m["path"]) for m in LINE.finditer(message)
    ]
    return LINE.sub("", message).strip(), files


def _claims(card: AgentCard, kinds: set[str], words: str) -> bool:
    rule = card.attachment_route
    if rule is None or not kinds <= set(rule.kinds):
        return False
    return not rule.patterns or any(re.search(p, words, re.IGNORECASE) for p in rule.patterns)


def attachment_route(registry: AgentRegistry, message: str) -> RoutingDecision | None:
    """A delegation when exactly one card claims these attachment kinds for these words."""
    words, files = split_attachments(message)
    if not files:
        return None
    kinds = {f.kind for f in files}
    claimed = [c for c in registry.workers() if _claims(c, kinds, words)]
    if len(claimed) != 1:
        return None  # nothing clear, or two agents claim it: the Router model decides
    return RoutingDecision(
        action="delegate",
        confidence=1.0,
        steps=[RouteStep(agent=claimed[0].id, goal=message[:MAX_GOAL])],
    )
