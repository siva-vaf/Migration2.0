"""LangGraph checkpointer that keeps a run's latest checkpoint in one JSON file in its job folder.

LangGraph saves a checkpoint after every step (the full graph state plus which node runs next) and,
for the step that is running, the writes of tasks that already finished or failed. With these, a
run stopped in the middle (every model unavailable, or a server restart) continues with
``graph.invoke(None, config)``: LangGraph loads the checkpoint and runs the node that did not finish.

This is LangGraph's own :class:`InMemorySaver`, plus:

* only the **latest** checkpoint of each thread is kept (older ones, their pending writes and the
  channel values only they referenced are dropped), so memory and file size stay at about one
  graph state;
* after every change the three tables are written to ``checkpoint.json`` (atomically, as JSON with
  base64 payloads; no pickle), and read back when the saver is created, so a paused run survives
  a restart of the backend.

The payloads are LangGraph's own serialisation of :class:`MigrationState`, which never holds API
keys (they live only in the in-memory job context).
"""

from __future__ import annotations

import base64
import json
import logging
import threading
from collections import defaultdict
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from app.jobs.store import atomic_write_text

logger = logging.getLogger(__name__)
FORMAT = 1


def _enc(typed: tuple[str, bytes]) -> list[str]:
    return [typed[0], base64.b64encode(typed[1]).decode("ascii")]


def _dec(item: list[str]) -> tuple[str, bytes]:
    return item[0], base64.b64decode(item[1])


class FileCheckpointSaver(InMemorySaver):
    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path
        self._io_lock = threading.Lock()
        if path.is_file():
            self._load()

    # ------------------------------------------------------------------ LangGraph hooks
    def put(self, config, checkpoint, metadata, new_versions):  # type: ignore[override]
        result = super().put(config, checkpoint, metadata, new_versions)
        self._prune()
        self._save()
        return result

    def put_writes(self, config, writes, task_id, task_path: str = "") -> None:  # type: ignore[override]
        super().put_writes(config, writes, task_id, task_path)
        self._save()

    def delete_thread(self, thread_id: str) -> None:
        super().delete_thread(thread_id)
        self._save()

    # ------------------------------------------------------------------ keep one checkpoint
    def _prune(self) -> None:
        for thread_id, namespaces in self.storage.items():
            for ns, checkpoints in namespaces.items():
                if len(checkpoints) <= 1:
                    continue
                latest = max(checkpoints)  # checkpoint ids sort by time
                for old in [cid for cid in checkpoints if cid != latest]:
                    del checkpoints[old]
                    self.writes.pop((thread_id, ns, old), None)
                kept = self.serde.loads_typed(checkpoints[latest][0])
                versions = kept.get("channel_versions", {})
                for key in [k for k in self.blobs if k[0] == thread_id and k[1] == ns]:
                    if versions.get(key[2]) != key[3]:
                        del self.blobs[key]

    # ------------------------------------------------------------------ file
    def _save(self) -> None:
        data = {
            "format": FORMAT,
            "storage": [[thread, ns, cid, _enc(cp), _enc(meta), parent]
                        for thread, namespaces in self.storage.items()
                        for ns, checkpoints in namespaces.items()
                        for cid, (cp, meta, parent) in checkpoints.items()],
            "writes": [[list(outer), list(inner), [task_id, channel, _enc(value), task_path]]
                       for outer, items in self.writes.items()
                       for inner, (task_id, channel, value, task_path) in items.items()],
            "blobs": [[list(key), _enc(value)] for key, value in self.blobs.items()],
        }
        with self._io_lock:
            atomic_write_text(self.path, json.dumps(data))

    def _load(self) -> None:
        try:
            data: dict[str, Any] = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("format") != FORMAT:
                raise ValueError(f"unknown checkpoint format {data.get('format')!r}")
            storage: defaultdict = defaultdict(lambda: defaultdict(dict))
            for thread, ns, cid, cp, meta, parent in data["storage"]:
                storage[thread][ns][cid] = (_dec(cp), _dec(meta), parent)
            writes: defaultdict = defaultdict(dict)
            for outer, inner, (task_id, channel, value, task_path) in data["writes"]:
                writes[tuple(outer)][tuple(inner)] = (task_id, channel, _dec(value), task_path)
            blobs = {tuple(key): _dec(value) for key, value in data["blobs"]}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.error("checkpoint %s could not be read: %s", self.path, exc)
            return
        self.storage, self.writes, self.blobs = storage, writes, blobs


def has_checkpoint(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0
