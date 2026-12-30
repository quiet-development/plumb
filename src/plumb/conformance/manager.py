"""ConformanceManager: the conformance subsystem's one entry point."""

from pathlib import Path

from plumb.conformance.code_access import CodeAccess
from plumb.conformance.contracts import ConformanceResult
from plumb.conformance.report_engine import ReportEngine
from plumb.conformance.surfaces_engine import SurfacesEngine
from plumb.inputs.contracts import PlumbError, refusals
from plumb.inputs.design_document_access import DesignDocumentAccess
from plumb.inputs.service_layout_access import ServiceLayoutAccess
from plumb.inputs.source_access import SourceAccess


class ConformanceManager:
    def __init__(self, root: Path) -> None:
        self._root = root
        self._layout = ServiceLayoutAccess(root)
        self._documents = DesignDocumentAccess(root)
        self._code = CodeAccess(root)
        self._surfaces = SurfacesEngine()
        self._reports = ReportEngine()

    def check(self, document: str) -> ConformanceResult:
        """`plumb conformance <document>` (the conformance check, T2-D2)."""
        layout = self._layout.read()
        target = self._documents.read(document)
        documents = self._documents.read_all()
        # The same reading step and refusals as `plumb check` (Juval, 2026-12-21): a tree with
        # an unread file or an unplaced, unlisted or ambiguous module can't be classified, so
        # nothing is.
        source = SourceAccess(
            self._root,
            str(self._code.folder(layout.root_package)),
            remedy="plumb conformance reads the root package from src/ or the repo root: "
            "move it to one of them",
        )
        refused = refusals(layout, source.read(layout.root_package, parse=False))
        if refused:
            raise PlumbError(
                "refusal: the conformance check can't evaluate this tree\n"
                + "\n".join(f"  {line}" for line in refused.lines())
            )
        code = self._code.graph(layout.root_package)
        with_rows = {row.service for row in target.contracts}
        modules = self._code.contract_modules(
            layout.root_package,
            {s.contract: s.package for s in layout.services if s.contract and s.name in with_rows},
        )
        report = self._surfaces.check(target, layout, documents, code, modules)
        record = self._reports.record(report)
        return ConformanceResult(ok=report.ok, json=record, markdown=self._reports.markdown(record))
