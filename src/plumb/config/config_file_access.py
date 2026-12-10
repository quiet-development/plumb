"""Reads and writes the generated import-linter configs in the target repo."""

import tomllib
from pathlib import Path

from plumb.config.contracts import COMPOSITION_FILE, EDGES_FILE, ConfigText
from plumb.inputs.contracts import PlumbError


class ConfigFileAccess:
    def __init__(self, root: Path) -> None:
        self._root = root

    def read(self) -> ConfigText:
        return ConfigText(
            composition=self._text(COMPOSITION_FILE),
            edges=self._text(EDGES_FILE),
        )

    def committed_edge_rules(self) -> list[dict]:
        """The committed allow-list's import rules (import-linter contracts), or none."""
        text = self._text(EDGES_FILE)
        if not text:
            return []
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise PlumbError(f"{EDGES_FILE}: not valid TOML: {exc}") from exc
        return list(data.get("tool", {}).get("importlinter", {}).get("contracts", []))

    def write(self, config: ConfigText) -> None:
        (self._root / COMPOSITION_FILE).write_text(config.composition, encoding="utf-8")
        (self._root / EDGES_FILE).write_text(config.edges, encoding="utf-8")

    def _text(self, name: str) -> str:
        path = self._root / name
        return path.read_text(encoding="utf-8") if path.is_file() else ""
