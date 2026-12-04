"""In-memory item store: framework-independent business logic."""
from __future__ import annotations

import threading


class ItemStore:
    """Thread-safe CRUD store for items with a name and a non-negative price."""

    def __init__(self) -> None:
        self._items: dict[int, dict] = {}
        self._next_id = 1
        self._lock = threading.Lock()

    @staticmethod
    def _validate(name, price) -> tuple[str, float]:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name is required")
        try:
            price = float(price)
        except (TypeError, ValueError):
            raise ValueError("price must be a number") from None
        if price < 0:
            raise ValueError("price must be >= 0")
        return name.strip(), price

    def list(self) -> list[dict]:
        with self._lock:
            return [dict(item) for item in self._items.values()]

    def get(self, item_id: int) -> dict | None:
        with self._lock:
            item = self._items.get(item_id)
            return dict(item) if item else None

    def create(self, name, price=0) -> dict:
        name, price = self._validate(name, price)
        with self._lock:
            item = {"id": self._next_id, "name": name, "price": price}
            self._items[self._next_id] = item
            self._next_id += 1
            return dict(item)

    def update(self, item_id: int, data: dict) -> dict | None:
        with self._lock:
            current = self._items.get(item_id)
            if current is None:
                return None
        name, price = self._validate(data.get("name", current["name"]), data.get("price", current["price"]))
        with self._lock:
            current.update(name=name, price=price)
            return dict(current)

    def delete(self, item_id: int) -> bool:
        with self._lock:
            return self._items.pop(item_id, None) is not None
