"""Clock (Utility): the contract every layer may depend on."""

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    def tell_the_time(self) -> datetime: ...
