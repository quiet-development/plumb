import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

TARGET = Path(__file__).parent / "fixtures" / "target"

SERVICES_HEAD = (
    "| Service | Layer | Encapsulates | Introduced in | Calls |\n"
    "|---------|-------|--------------|---------------|-------|\n"
)
CONTRACTS_HEAD = (
    "| Service | Contract | Operation | Input | Output | Type pair |\n"
    "|---------|----------|-----------|-------|--------|-----------|\n"
)
INCREMENTS_HEAD = (
    "| ID | Increment | Kind | Pulse | Touches | Depends on | Order | Decided by | Published |\n"
    "|----|-----------|------|-------|---------|------------|-------|------------|-----------|\n"
)


@pytest.fixture
def make_target(tmp_path: Path) -> Callable[..., Path]:
    """A copy of the test target (the sandbox skeleton). `keep_docs=False` empties docs/design/."""

    def _factory(keep_docs: bool = True) -> Path:
        root = tmp_path / "target"
        shutil.copytree(TARGET, root)
        if not keep_docs:
            for doc in (root / "docs" / "design").glob("*.md"):
                doc.unlink()
        return root

    return _factory


@pytest.fixture
def make_document() -> Callable[..., Path]:
    """Writes a wayfinder-design/2 document. `services`: (name, layer, calls) with calls None for
    a blank cell; `increments`: (id, touches, depends_on, published); `contracts`: (service,
    contract, operation, input, output)."""

    def _factory(
        root: Path,
        map_name: str,
        services: list[tuple[str, str, str | None]],
        increments: list[tuple[str, str, str, str]],
        status: str = "cleared",
        fmt: str = "wayfinder-design/2",
        contracts: list[tuple[str, str, str, str, str]] | None = None,
    ) -> Path:
        rows = "".join(f"| {s} | {layer} | | | {calls or ''} |\n" for s, layer, calls in services)
        incs = "".join(
            f"| {i} | {i}: work | | | {touches} | {deps} | 1 | scratch:x.md | {published} |\n"
            for i, touches, deps, published in increments
        )
        ops = "".join(f"| {' | '.join(c)} | |\n" for c in contracts or [])
        contracts_section = f"## Contracts\n\n{CONTRACTS_HEAD}{ops}\n" if ops else ""
        text = (
            f"---\nformat: {fmt}\nmap: {map_name}\nstatus: {status}\n"
            "revision: 1\nchanged: []\n---\n\n"
            f"# {map_name}\n\n## Services\n\n{SERVICES_HEAD}{rows}\n"
            f"{contracts_section}"
            f"## Increments\n\n{INCREMENTS_HEAD}{incs}\n## Rules and planning assumptions\n\n"
        )
        path = root / "docs" / "design" / f"{map_name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    return _factory


@pytest.fixture
def lint() -> Callable[[Path, str], subprocess.CompletedProcess[str]]:
    """Runs lint-imports on a target with one config."""

    def _run(root: Path, config: str) -> subprocess.CompletedProcess[str]:
        lint_imports = shutil.which("lint-imports")
        assert lint_imports, "lint-imports is not on PATH; run under `uv run`"
        # PYTHONPATH puts the target first; COLUMNS stops the report wrapping long names.
        env = {**os.environ, "PYTHONPATH": str(root / "src"), "COLUMNS": "200"}
        return subprocess.run(
            [lint_imports, "--config", config, "--no-cache"],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    return _run
