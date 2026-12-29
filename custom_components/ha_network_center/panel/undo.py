"""What the last answers of an administrator wrote, kept in memory so that each can be undone just after it."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

# How many answers of a kind can be undone: more than one window gives before it is closed.
MAX_UNDO = 32


def undoable(answers: dict[str, Any], answer: Any) -> str:
    """Keep what an answer wrote, the oldest leaving first; return the token that names it."""
    while len(answers) >= MAX_UNDO:
        answers.pop(next(iter(answers)))
    token = uuid4().hex
    answers[token] = answer
    return token
