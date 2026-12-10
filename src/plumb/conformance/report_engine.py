"""The conformance record: JSON is the record, and the Markdown is rendered from it (T2-D2)."""

import json
from dataclasses import asdict

from plumb.conformance.contracts import MATCH, SURFACES, ConformanceReport

FORMAT = "plumb-conformance/1"
TITLES = {"modules": "Modules", "call_edges": "Call edges", "operations": "Operations"}


class ReportEngine:
    def record(self, report: ConformanceReport) -> str:
        return (
            json.dumps(
                {
                    "format": FORMAT,
                    "document": report.document,
                    "map": report.map,
                    "surfaces": {
                        name: {
                            "findings": [asdict(f) for f in report.surfaces[name].findings],
                            "not_checked": [asdict(n) for n in report.surfaces[name].not_checked],
                        }
                        for name in SURFACES
                    },
                },
                indent=2,
            )
            + "\n"
        )

    def markdown(self, record: str) -> str:
        data = json.loads(record)
        lines = [f"# Conformance: {data['map']}", "", f"Document: `{data['document']}`", ""]
        for name in SURFACES:
            surface = data["surfaces"][name]
            findings = surface["findings"]
            counts = {
                kind: sum(f["finding"] == kind for f in findings)
                for kind in (MATCH, "surplus", "shortfall")
            }
            lines += [f"## {TITLES[name]}", ""]
            lines.append(", ".join(f"{n} {kind}" for kind, n in counts.items()) + ".")
            lines.append("")
            if findings:
                lines += ["| Finding | Service | Subject | Detail |", "|---|---|---|---|"]
                lines += [
                    f"| {f['finding']} | {_cell(f['service'] or '')} "
                    f"| {_code(_cell(f['subject']))} | {_cell(f['detail'])} |"
                    for f in findings
                ]
                lines.append("")
            if surface["not_checked"]:
                lines += ["Not checked (not a finding):", ""]
                lines += [f"- {n['service']}: {n['reason']}" for n in surface["not_checked"]]
                lines.append("")
        return "\n".join(lines)


def _cell(text: str) -> str:
    """A `|` in a table cell is written `\\|`; plumb's document reader reads it back as `|`."""
    return text.replace("|", "\\|")


def _code(subject: str) -> str:
    return f"`{subject}`" if subject else ""
