"""ImportsManager: the entry point of the import-direction step's own rules (T2-D36)."""

from pathlib import Path

from plumb.imports.contracts import ImportsReport, RulesReport
from plumb.imports.lint_access import LintAccess
from plumb.imports.rules_engine import ImportRulesEngine
from plumb.imports.source_access import SourceAccess
from plumb.inputs.service_layout_access import ServiceLayoutAccess


class ImportsManager:
    def __init__(self, root: Path, python_path: str) -> None:
        self._layout = ServiceLayoutAccess(root)
        self._source = SourceAccess(root, python_path)
        self._rules = ImportRulesEngine()
        self._lint = LintAccess(root, python_path)

    def check(self) -> ImportsReport:
        """`plumb imports`: run in the import-direction step, before lint-imports."""
        layout = self._layout.read()
        source = self._source.read(layout.root_package)
        in_repo = self._source.in_repo(self._rules.candidate_names(source))
        return self._rules.report(layout, source, in_repo)

    def lint(self, config_file: str) -> RulesReport:
        """`plumb check`: lint-imports on one config, skipping what the tree can't have (T2-D47)."""
        layout = self._layout.read()
        source = self._source.read(layout.root_package)
        config, skipped = self._rules.runnable(
            self._lint.read(config_file), layout, source.graph_modules
        )
        return RulesReport(skipped, self._lint.run(config))
