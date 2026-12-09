"""Clock (Utility): the contract every layer may depend on."""

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...
