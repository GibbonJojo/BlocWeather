"""Collectors: one module per service. Each stores raw payloads via `Database.add_snapshot`."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CollectResult:
    saved: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return f"saved={self.saved} skipped={self.skipped} errors={len(self.errors)}"
