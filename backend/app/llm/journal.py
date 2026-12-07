"""Model answers of the graph node that is running, so a paused run does not pay for them twice.

When every model is unavailable, the run pauses in the middle of a node (e.g. after 40 of 60 files
were migrated). On resume, LangGraph runs that node again from its start (the last checkpoint is
the state *before* the node). The node then asks the same questions in the same order; the answers
recorded here are returned again without calling the model, so only the remaining questions reach
the model.

* A *slot* is (node step, question hash, n-th time this question is asked in this node), so asking
  the same question twice still gets two separate answers, in order.
* :meth:`begin` is called when a node starts: answers of other nodes are dropped, so the file only
  ever holds the answers of one node.
* Token counts are stored with each answer; a replayed answer adds them to the run's usage. They
  were spent once, and the paused node's usage was never part of the checkpoint, so nothing is
  counted twice.

The file lives in the run's job folder and is removed with it. It holds model answers (code and
analysis), never API keys.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections import Counter
from pathlib import Path

from app.llm.base import RawResponse

logger = logging.getLogger(__name__)

Slot = tuple[str, int]


class AnswerJournal:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.scope = ""
        self._lock = threading.Lock()
        self._answers: dict[Slot, RawResponse] = {}
        self._asked: Counter[str] = Counter()
        self.replayed = 0

    def begin(self, scope: str) -> None:
        """A node starts (``scope`` = "<langgraph step>:<node>"): keep only answers recorded for it."""
        with self._lock:
            self.scope, self._answers, self._asked, self.replayed = scope, {}, Counter(), 0
            kept: list[str] = []
            for line in self._read_lines():
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if item.get("scope") != scope:
                    continue
                kept.append(line)
                self._answers[(item["key"], int(item["n"]))] = RawResponse(
                    text=item["text"], prompt_tokens=int(item.get("prompt_tokens", 0)),
                    completion_tokens=int(item.get("completion_tokens", 0)))
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text("".join(f"{line}\n" for line in kept), encoding="utf-8")
            except OSError:
                logger.warning("answer journal %s could not be written", self.path)

    def _read_lines(self) -> list[str]:
        try:
            return [line for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        except OSError:
            return []

    def slot(self, agent: str, system: str, prompt: str, schema: str) -> Slot:
        """The slot of this question: its hash and how often it was already asked in this node."""
        key = hashlib.sha256(json.dumps([agent, system, prompt, schema]).encode("utf-8")).hexdigest()
        with self._lock:
            n = self._asked[key]
            self._asked[key] += 1
        return key, n

    def replay(self, slot: Slot) -> RawResponse | None:
        with self._lock:
            answer = self._answers.get(slot)
            if answer is not None:
                self.replayed += 1
            return answer

    def record(self, slot: Slot, raw: RawResponse) -> None:
        item = {"scope": self.scope, "key": slot[0], "n": slot[1], "text": raw.text,
                "prompt_tokens": raw.prompt_tokens, "completion_tokens": raw.completion_tokens}
        with self._lock:
            self._answers[slot] = raw
            try:
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(item) + "\n")
            except OSError:
                logger.warning("answer journal %s could not be written", self.path)
