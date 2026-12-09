"""ConfigManager: the config subsystem's one entry point."""

import difflib
from pathlib import Path

from plumb.config.config_file_access import ConfigFileAccess
from plumb.config.contracts import (
    COMPOSITION_FILE,
    EDGES_FILE,
    CheckReport,
    ConfigText,
    StaleFile,
)
from plumb.config.declaration_engine import DeclarationEngine
from plumb.config.design_document_access import DesignDocumentAccess
from plumb.config.rules_engine import RulesEngine
from plumb.config.service_layout_access import ServiceLayoutAccess


class ConfigManager:
    def __init__(self, root: Path) -> None:
        self._layout = ServiceLayoutAccess(root)
        self._documents = DesignDocumentAccess(root)
        self._files = ConfigFileAccess(root)
        self._declarations = DeclarationEngine()
        self._rules = RulesEngine()

    def generate(self) -> None:
        """`plumb config`: write both configs."""
        self._files.write(self._expected())

    def check(self) -> CheckReport:
        """`plumb config --check` (the config check, T2-D2): report a stale config."""
        expected = self._expected()
        actual = self._files.read()
        stale = [
            StaleFile(path=name, diff=_diff(name, have, want))
            for name, have, want in (
                (COMPOSITION_FILE, actual.composition, expected.composition),
                (EDGES_FILE, actual.edges, expected.edges),
            )
            if have != want
        ]
        return CheckReport(stale=tuple(stale))

    def _expected(self) -> ConfigText:
        layout = self._layout.read()
        declarations = self._declarations.declarations(layout, self._documents.read_all())
        return self._rules.config(layout, declarations, self._files.committed_edge_rules())


def _diff(name: str, have: str, want: str) -> str:
    return "".join(
        difflib.unified_diff(
            have.splitlines(keepends=True),
            want.splitlines(keepends=True),
            fromfile=f"{name} (committed)",
            tofile=f"{name} (generated)",
        )
    )
