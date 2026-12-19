"""ImportsManager: the entry point of the import-direction step's own rules (T2-D36)."""

from pathlib import Path

from plumb.imports.contracts import ImportsReport
from plumb.imports.rules_engine import ImportRulesEngine
from plumb.imports.source_access import SourceAccess
from plumb.inputs.service_layout_access import ServiceLayoutAccess


class ImportsManager:
    def __init__(self, root: Path, python_path: str) -> None:
        self._layout = ServiceLayoutAccess(root)
        self._source = SourceAccess(root, python_path)
        self._rules = ImportRulesEngine()

    def check(self) -> ImportsReport:
        """`plumb imports`: run in the import-direction step, before lint-imports."""
        layout = self._layout.read()
        source = self._source.read(layout.root_package)
        in_repo = self._source.in_repo(self._rules.candidate_names(source))
        return self._rules.report(layout, source, in_repo)
