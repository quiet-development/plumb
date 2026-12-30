"""ImportsManager: the entry point of the import-direction step's own rules (T2-D36)."""

from pathlib import Path

from plumb.imports.contracts import ImportsReport, RulesReport
from plumb.imports.lint_access import LintAccess
from plumb.imports.rules_engine import ImportRulesEngine
from plumb.inputs.contracts import PlumbError
from plumb.inputs.service_layout_access import ServiceLayoutAccess
from plumb.inputs.source_access import SourceAccess


class ImportsManager:
    def __init__(self, root: Path, python_path: str) -> None:
        self._layout = ServiceLayoutAccess(root)
        self._source = SourceAccess(
            root,
            python_path,
            remedy="set the python-path input to the folder that holds it (`.` for the repo root)",
        )
        self._rules = ImportRulesEngine()
        self._lint = LintAccess(root, python_path)

    def check(self, findings: bool = True) -> ImportsReport:
        """`plumb imports`: run in the import-direction step, before lint-imports. With
        `findings=False`, the refusals only: no escaping-import walk."""
        layout = self._layout.read()
        source = self._source.read(layout.root_package, parse=findings)
        names = self._rules.candidate_names(source) if findings else frozenset()
        in_repo = self._source.in_repo(names, layout.root_package)
        return self._rules.report(layout, source, in_repo, findings=findings)

    def lint(self, config_file: str) -> RulesReport:
        """`plumb check`: lint-imports on one config, skipping what the tree can't have (T2-D47)."""
        layout = self._layout.read()
        source = self._source.read(layout.root_package, parse=False)
        config, skipped, missing = self._rules.runnable(
            self._lint.read(config_file), layout, source.graph_modules
        )
        if missing:
            raise PlumbError(_missing(config_file, missing, set(layout.layer_packages.values())))
        return RulesReport(skipped, self._lint.run(config))


def _missing(config_file: str, missing: tuple[str, ...], layer_packages: set[str]) -> str:
    """One remedy per kind of missing module: a [layers] package has no folder; any other
    name is not in the code under that name (review 7, F9)."""
    layers = [m for m in missing if m in layer_packages]
    names = [m for m in missing if m not in layer_packages]
    lines = [
        f"{config_file}: layer package {m} does not exist; create it (a folder with an "
        "__init__.py) or fix its name in [layers]"
        for m in layers
    ]
    if names:
        lines.append(
            f"{config_file}: {', '.join(names)} not in the import graph and in no layout "
            "service package that is not built yet; check the service layout's names"
        )
    return "\n".join(lines)
