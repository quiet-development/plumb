"""Clock (Utility): implementation. Only the composition root imports this module."""

from datetime import UTC, datetime


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)
