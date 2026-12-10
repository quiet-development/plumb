"""Clock (Utility): implementation. Only the composition root imports this module."""

from datetime import UTC, datetime


class SystemClock:
    def tell_the_time(self) -> datetime:
        return datetime.now(UTC)
