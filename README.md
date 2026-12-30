# plumb

plumb keeps a Python repo's imports true to its design. The repo is laid out in Löwy's closed
layers (Client, Manager, Engine, ResourceAccess, Utility). Its design documents are
`wayfinder-design/2` documents in `docs/design/`.

| Command | Check | When it runs | What it reports |
|---|---|---|---|
| `plumb config` | — | by hand, after a design document or the service layout changes | writes `importlinter.composition.toml` and `importlinter.edges.toml` |
| `plumb config --check` | the config check | every PR | a stale config (exit 1, with a diff) |
| `plumb imports` | the import-direction check: its own rules, before the composition rules | every PR | an escaping or dynamic import (exit 1); a refusal for an unread file, an unplaced module, an unlisted module or an ambiguous module (exit 2) |
| `plumb check composition-rules` | the import-direction check: `plumb imports`, then lint-imports on the composition rules | every PR | what `plumb imports` reports, and imports the composition rules forbid (exit 1) |
| `plumb check edge-rules` | the import-direction check: the refusals of `plumb imports`, then lint-imports on the edge rules | every PR (advisory until calibrated) | the refusals of `plumb imports` (exit 2), and imports the edge rules forbid (exit 1) |
| `plumb conformance <document>` | the conformance check | once per delivered map | a match, surplus or shortfall per finding, on three surfaces (exit 1 if any finding is not a match); the same refusals as `plumb imports` (exit 2) |

Exit codes for `plumb`: 0 ok; 1 a finding (a stale config, a forbidden import, a broken
contract, or a conformance finding that is not a match); 2 a refusal: input the check can't
evaluate, named in the message. A refusal is not a finding, and neither is not checked.

A service declared in a cleared document before its package exists is a normal state partway
through a map (T2-D47). `plumb config` still writes its contracts, so the config doesn't change
when the package lands. `plumb check` skips a contract whose protected modules are all in a
layout service package that is not in the import graph, and prints it as "not checked (not a
finding)"; it drops a declared importer in such a package, which imports nothing. Any other
missing module (a misnamed composition root, exemption or contract module) is not skipped: it
is a refusal (exit 2) that names it.
Conformance runs once per delivered map, where that state no longer holds: it reports a declared
service with no package as a modules shortfall, and an edge to it as a call-edges shortfall
(T2-D47 as amended 2026-12-21). The one exception is a stranded service (its `Introduced in`
names a withdrawn increment): the document can't say it was built and its row can't be removed,
so it is Not checked (T2-D16). The skip is safe because of the refusals, which both rules run first: a package built
under a name the layout doesn't give is refused, not skipped. Only `composition-rules` reports
escaping and dynamic imports.

A target pins one plumb commit, named by its tag, and that commit locks every dependency that can
change a verdict: `import-linter`, `grimp` and `griffelib` are pinned with `==` to the versions in
`uv.lock`, and CI's `pins` job installs plumb the way a target does and checks them (T2-D38 (d)).

## Use it

GitHub Actions, pinned to a tag:

```yaml
jobs:
  config-check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: quiet-development/plumb@v0.5.0
        with:
          check: config            # or composition-rules, edge-rules
```

Inputs: `check` (required), `root` (default `.`), `python-path` (default `src`, the one
folder that holds the root package, relative to `root`; plumb runs lint-imports in it). Run
each check as its own job, so each is its own status check.
From `v0.3.0`, `composition-rules` replaces `check: import-direction` and `edge-rules` replaces
`check: import-edges`; the old names fail (exit 2). The check is the import-direction check, and
the input names its rules (T2-D19). `v0.3.0` also changes the generated text (a rule's id and
name, the header, the failure guidance), so run `plumb config` and commit the configs with the
tag bump, or the config check fails. A service in a `revising` document keeps its committed
rules, old guidance text included, until the document is cleared again.
From `v0.4.0`, a service package inside another service package or inside an exemption package is
a refusal (exit 2) in both `plumb` checks, and a Client no longer appears under Not checked
in the conformance report. The generated text does not change.
From `v0.5.0`, the Action runs `plumb check`, and `composition-rules` runs `plumb imports` before
`lint-imports` (see below); call `plumb check`, not raw `lint-imports`, outside the Action too. A
contract whose protected package is not built yet is not checked (not a finding); conformance
reports such a service as a modules shortfall unless it is stranded, as at `v0.4.0`. A tree
with an unread file, an unplaced module or an unlisted module is refused (exit 2) by `plumb check` and, from the
same function, by `plumb conformance`, whose modules surface no longer reports an unplaced
module as a surplus. So is an ambiguous module: a module name two or more files give, such as
`foo.py` beside `foo/__init__.py`, or `foo.bar.py` beside `foo/bar.py`, since lint-imports reads
at most one of them. A plain module directly under a layer package that the layout does not
place is an unplaced module and is refused, whatever imports it. At `v0.4.0` it passed
`edge-rules` always, and passed `composition-rules` when nothing imported it or only a layer
above did. A deliberately shared module takes an `[exemptions]` entry with its reason. An escaping or dynamic import
fails the check (exit 1). lint-imports' exit code is a verdict only when its output holds
the contracts summary (`Contracts: N kept, M broken.`). Without one (for example a contract
option lint-imports can't parse, or a crash because a module in the `python-path` folder is
named like a standard-library module or a lint-imports dependency), `plumb check` refuses
(exit 2) and prints lint-imports' output. `plumb imports` reads the root package only in the `python-path`
folder: a target with its root package at the repo root sets `python-path: "."`, or the step
refuses. `python-path` is now one folder, not a PYTHONPATH list: a value that names more than
one (`src:gen`) is refused (exit 2). The dependencies are pinned exactly; Python's own version
is not. Known gap: `plumb imports` (so `composition-rules`) parses the target with the Python plumb
runs on (in the Action, `uvx` takes the runner image's default and ignores `.python-version`),
so a file that uses syntax newer than that Python is refused (exit 2), though lint-imports alone
reads it. `edge-rules` and `plumb conformance` need no parse and read it as at `v0.4.0`. The
message names plumb's Python; run plumb on the target's (`uvx --python <version>`). An Action
input for the target's Python is queued before the first target that needs it. The generated text does not change.

Azure Pipelines: `ci/azure/plumb.yml`, a step template (untested; no Azure target yet). Set its
`version` to the full commit SHA with the tag as a comment: `version: <SHA> # v0.5.0` (T2-D46).

Anywhere else: `uvx --from git+https://github.com/quiet-development/plumb@<SHA> plumb check
composition-rules` (or `edge-rules`, or `plumb config --check`), with `<SHA>` the full commit SHA
of the tag you pin.

## The import-direction step's own rules

The composition and edge rules are true only if what they assume holds. `plumb imports` checks
it, on the graph `lint-imports` reads, before `lint-imports` runs (T2-D36). The target's package
is the service layout's `root_package`, in the `python-path` folder.

- **Unread file** (a refusal): a `.py` file under the target's package that is not a module in
  the import graph, for example in a folder with no `__init__.py`. `plumb check` and
  `plumb conformance` both refuse it (exit 2). When every segment of its path below the package
  folder (each folder, and the file name less `.py`) is a Python identifier and not a keyword
  (`class`, `import`), put an `__init__.py` in every folder under the root package. Otherwise no
  import can name it: the message names the first segment no import can name and says to rename
  it or move it out of the root package.
- **Unplaced module** (a refusal): a module, a package or a plain `.py` file, directly under a
  layer or grouping package that the service layout places as no service, exemption or grouping
  package. `plumb check` and `plumb conformance` both refuse it (exit 2); both call one function,
  `place_packages`, whose fourth group is `unplaced`. If it is a service, add its entry; if it is
  shared on purpose, add an `[exemptions]` entry with its reason (its `package` key names a
  module, so a plain `.py` file is allowed); otherwise move it into a service's package.
- **Unlisted module** (a refusal): a module in the import graph, under the target's package,
  for which plumb's listing of that package has no file, for example in a folder reached
  through a symlink (grimp follows the link; plumb's listing does not). `lint-imports` reads it
  and plumb's own rules do not, so both checks refuse it (exit 2): the reverse of an unread
  file, so plumb's rules read what `lint-imports` reads (T2-D51). Make the linked folder a real
  folder.
- **Ambiguous module** (a refusal): a module name that two or more files in plumb's listing of
  the target's package give, for example `foo.py` beside `foo/__init__.py`, or `foo.bar.py`
  beside `foo/bar.py`. The import graph has one module for the name, so `lint-imports` reads at
  most one of those files, and nothing says which. `plumb check` and `plumb conformance` both
  refuse it (exit 2), naming every file: rename all but one (T2-D59).
- **Escaping import** (a forbidden import): an import in the target's package whose dotted name
  is not under the root package and, read folder by folder from the `python-path` folder or the
  repository root (with or without `__init__.py`), names a file in the repository, whatever
  Python would load at run time. Where the file sits doesn't matter: `src.sandbox.x` names a file
  inside the target's package by a name lint-imports doesn't read, and Python loads it a second
  time under that name. A relative import is read as the absolute name Python gives it. A name
  that ends at a folder with no `__init__.py` names no file and is not one. An import names a
  file when the walk reaches `name.py`, or a folder's `__init__.py`, at any segment. For
  `from a.b import c`, plumb tries `a.b.c`, then `a.b`. The walk matches each segment in its own
  case, walks a folder before a `name.py` beside it, and doesn't follow a link out of the
  repository. A standard-library name gets no exception, and an installed package of the same
  name is not an exemption: plumb reads only the repository tree. The message names the file;
  for a file inside the target's package it gives the name to import it by, and when the walk
  crossed a folder with no `__init__.py`, it says to rename that folder or fix the import. Adding
  `__init__.py` does not fix it (T2-D43, as restated 2026-12-21).
- **Dynamic import** (a forbidden import): an import in the target's package made by a call
  (`importlib.import_module`, `__import__`, an `importlib.util` loader, an
  `importlib.machinery` file loader, `runpy.run_module`, `runpy.run_path`,
  `pkgutil.resolve_name`, `zipimport.zipimporter`) rather than an import statement. Only these
  named forms are found; `getattr(importlib, name)` gets past them.

No exemption allows an escaping or dynamic import. A refusal stops the step before
`lint-imports`; a finding doesn't, so one run shows both causes.

## The service layout

`service-layout.toml` at the target repo root places each service at its package, names the
composition root and records each exemption with its reason. It is target-owned.

```toml
root_package = "sandbox"

[layers]                      # each layer's package, directly under root_package
Client = "sandbox.clients"
Manager = "sandbox.managers"
Engine = "sandbox.engines"
ResourceAccess = "sandbox.access"
Utility = "sandbox.utilities"

[composition_root]            # the one package that imports implementation modules
package = "sandbox.composition"
reason = "..."

[services.OrderingManager]
layer = "Manager"
package = "sandbox.managers.ordering"
contract = "sandbox.managers.ordering.contract"   # every layer but Client

[services.OrderingManager.contracts]  # each declared contract -> its Protocol in the contract module
OrderingManager = "Ordering"

[exemptions.<name>]           # optional; each needs a reason
package = "sandbox.<package>"
reason = "..."
```

## What plumb generates

Composition rules (DB-D19, DB-D20), for every service:
- no calls up (composition root, Client, Manager, Engine, ResourceAccess, Utility), exhaustive,
  so a package directly under the root that isn't a layer fails;
- Clients call Managers and Utilities only: no Client → Engine or ResourceAccess, and no
  Client → Client (T2-D23). Every package or module directly under the Client layer is one
  unit, so code two Clients share belongs in a Utility;
- no Manager → Manager, except a declared queued call (`<name> (queued)`), which may import
  only the callee's contract module;
- no Engine → Engine, no ResourceAccess → ResourceAccess.

Each "no X → X" rule has a twin for each grouping package in that layer (a proper ancestor of a
service package, read from the layout), named "(in <package>)": import-linter treats a listed
module as one unit, so services inside a grouping package need their own rule.
A service package can't be inside another service package or inside an exemption package (exit 2,
T2-D29): make them peers, or make the outer one a grouping package.

Edge rules (DB-D22), for each service B with a declaration:
- `B contract: declared callers only`: B's contract module is importable only by services whose
  `Calls` lists B, by B's own package, the composition root and the exemptions;
- `B implementation: composition root only`: the rest of B's package is importable only by B,
  the composition root and the exemptions. It covers the service's whole package except its
  contract module, so a new implementation module needs no regeneration.

Each edge rule is an allow-list, so it fails closed: a package the layout doesn't list is never
an allowed importer. The composition root is not an exemption: it wires every service, so every
edge rule allows it by definition. An exemption is a package allowed against the edge rules and
against the "no X → X" rules of its layer, for the reason the layout records. "No calls up" and
"no Client → Engine or ResourceAccess" apply no exemption.

## The conformance check

`plumb conformance docs/design/<map>.md` compares one cleared design document with the code, once
per delivered map (T2-D2). It prints Markdown; `--json <file>` also writes the record. The JSON is
the record and the Markdown is rendered from it. Per surface, the record has `findings` (each a
`match`, `surplus` or `shortfall`) and `not_checked` beside them.

| Surface | Match | Surplus | Shortfall |
|---|---|---|---|
| Modules | a declaring row whose package exists | a service package that no cleared or revising document declares | a declaring row whose package is not built (unless the service is stranded), or with no layout entry |
| Call edges | B is in A's `Calls` and A's code imports B | A's code imports B; B is not in A's `Calls` | B is in A's `Calls`; A's code doesn't import B, or B has no layout entry |
| Operations | a Contracts row whose method has the declared name, Input and Output | a public method on a bound Protocol that no row declares; any public method of an unbound Protocol in the contract module | a Contracts row with no method of that name, or one whose types differ |

- **Modules** are scanned from each layer package down (T2-D22 (9)). Each package under it is
  a layout service package (stop: a surplus if no cleared or revising document declares it), an
  exemption from `[exemptions]` (stop), a grouping package, which is a proper ancestor
  of any package the layout places: a service, an exemption or the composition root (look inside
  it; never a finding; T2-D22 (9) as amended 2026-12-21), or anything else, an unplaced module,
  which is refused before any surface runs (the refusal `plumb check` runs). What is
  declared is one rule, shared with `plumb config` (T2-D22 (10)): a declaring row in a cleared
  or revising document. A revising document's body is its last cleared revision.
- **Call edges** are read with grimp, for each declaring row A, from every module in A's
  package to any module in another service's package. The composition root is not a service,
  so it has no edges here.
- **The operations surface's population** is services that have a contract module. A service with
  no contract module gets no record. A service with a contract module but no Contracts rows in any
  cleared design document is Not checked, with that reason. A declaring service whose rows are
  only in another cleared design document is Not checked, and the reason names that document. A
  referenced service with rows in another cleared design document gets no record: this map doesn't
  change it. A revising document counts as its last cleared revision (T2-D32, T2-D33).
- **Operations** are read with griffe, statically (T2-D20, T2-D21). The layout binds each
  declared contract to a class in the service's contract module
  (`[services.<S>.contracts] <Contract> = "<Class>"`); a class rename changes the layout only.
  A class the contract module re-exports (`from ._proto import Ordering`) counts if it resolves
  inside the service's package; one that resolves outside it is a shortfall per operation, with
  that target in the detail; one griffe can't resolve is not found (T2-D22 (8)). The unbound
  Protocol scan reads the same set.
  An operation's method name is the operation with spaces replaced by `_` (`place an order` ->
  `place_an_order`). Its identity is the name, the annotation of its one parameter besides
  `self` (none if Input is blank) and its return annotation (`None` if Output is blank). A
  mismatch in any part is one shortfall (the declared operation) and one surplus (the built
  method). Annotations match as written: `PlaceOrderResult | None` does not match
  `Optional[PlaceOrderResult]` (T2-D22 (11)).
- **Table cells** may hold an escaped `\|`, which reads as `|` (T2-D22 (11)); the report escapes
  a `|` in its own cells the same way. Whether a Contracts cell may hold a union is
  DESIGN-FORMAT's question (T2-opname), not the reader's.
- **A built method that no operation name maps to** (for example `placeOrder`, which no
  lowercase words separated by spaces produce) is a surplus like any undeclared method. Its
  detail says "no conforming operation name maps to this method", so the triage can tell it
  from an operation the document forgot.
- **Not checked** is a record with its reason, never a finding and never a match: a service in
  the operations surface's population with no Contracts rows to compare; a declaring service whose
  package is not built, on the call-edges and operations surfaces, which have nothing to compare
  (its modules shortfall is the verdict); a stranded service whose package is not built, and an
  edge to it (T2-D16); or a service that only one of the document and
  the layout makes a Client (`plumb config` fails on that).
- **Input errors (exit 2):** the document is not cleared; an operation name is not lowercase
  words separated by single spaces, or is not unique in its service; a declared contract has no
  binding; a bound class is not a `typing.Protocol` (T2-D21 (4)); `--json` names a file that
  can't be written.
- The operations compared come only from this document (T2-D21 (2)); other documents are read
  only for whether they have Contracts rows for a service. plumb reads only the
  contract modules of services with Contracts rows in it, from one griffe load.
- **Not covered:** a grouping package's `__init__.py` can hold code or re-exports that make it a
  facade over its services. The modules surface doesn't see that (T2-D22 (9)).

## Design notes

- **Declarations.** A service's declaration is the `Calls` cell of its declaring row: a row for
  a service named in any increment's `Touches`, live or withdrawn (T2-D11 (1)). A referenced
  row is never a declaration. A stranded service's `Calls` is taken as written (T2-D12 (3)).
- **Latest, never the union.** Cleared documents are ordered by cross-map `Depends on`
  (`<map>:I<n>`): a document comes after every map it depends on, transitively. A service's
  declaration comes from the declaring documents no other declaring document comes after. If
  two such documents disagree, plumb fails; the order is wayfinder's to fix.
- **Tiers.** A service in the layout but in no cleared document gets the composition rules
  only. It is edge-enforced from the first cleared document that declares it.
- **Revising documents.** A service with a declaring row in a `revising` document keeps its
  committed edge rules, so the config check passes for it until the document is
  cleared again. Declarations of its callees come from cleared documents only.
- **Layers.** The design document is authoritative for the layer of any service it names; the
  layout's layer applies to rules-only services. plumb fails if the two disagree (T2-D3).
- **Three subsystems.** `plumb.config`, `plumb.conformance` and `plumb.imports` each have one
  Manager, and the CLI enters each through it. They share only `plumb.inputs`, the layout and document readers
  and their contract module.
- **Its own reader.** plumb reads only the front matter, Services, Contracts and Increments,
  and fails on anything it can't read (T2-D10: version 2 only). It doesn't import
  design-to-board's reader: that lives in another repo and trust domain, changes with
  design-to-board's checks, and validates far more than plumb needs. design-to-board runs the format's checks before a
  document is cleared.
- **The import-direction check reads no documents.** It reads only the generated config, the
  service layout and the code (T2-D2, framing (b)). The generator and the conformance check read documents.
- **The comment above each service's rules names the service only.** A service moving between
  documents, or between cleared and revising, changes no text unless a rule changes.

## Develop

```
uv sync
uv run pytest -q
uv run ruff check && uv run ruff format --check
uv run lint-imports            # plumb's own layers: cli -> managers -> engines -> access
```

`tests/fixtures/target` is a copy of the sandbox skeleton (`quiet-development/squadra-sandbox`)
with its configs generated by plumb. Its method names match the document's operation names,
and the layout binds every contract. After a change to what plumb generates, run
`uv run plumb config --root tests/fixtures/target`. `tests/test_import_direction.py` has a fixture
per rule of `plumb imports`; `lint-imports` alone passes each one.
