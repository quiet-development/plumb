# plumb

plumb keeps a Python repo's imports true to its design. The repo is laid out in Löwy's closed
layers (Client, Manager, Engine, ResourceAccess, Utility). Its design documents are
`wayfinder-design/2` documents in `docs/design/`.

| Command | Check | When it runs | What it reports |
|---|---|---|---|
| `plumb config` | — | by hand, after a design document or the service layout changes | writes `importlinter.composition.toml` and `importlinter.edges.toml` |
| `plumb config --check` | the config check | every PR | a stale config (exit 1, with a diff) |
| `lint-imports --config importlinter.composition.toml` | the import-direction check | every PR | forbidden imports: composition rules |
| `lint-imports --config importlinter.edges.toml` | the import-direction check, allow-list | every PR (advisory until calibrated) | imports of undeclared edges |

Exit codes for `plumb`: 0 ok, 1 stale config, 2 input error (the message says what to fix).
plumb pins `import-linter==2.15`, so one tag moves the generator and the checker together.

## Use it

GitHub Actions, pinned to a tag:

```yaml
jobs:
  config-check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: quiet-development/plumb@v0.1.0
        with:
          check: config            # or import-direction, import-edges
```

Inputs: `check` (required), `root` (default `.`), `python-path` (default `src`, the
PYTHONPATH for `lint-imports`). Run each check as its own job, so each is its own status check.

Azure Pipelines: `ci/azure/plumb.yml`, a step template (untested; no Azure target yet).

Anywhere else: `uvx --from git+https://github.com/quiet-development/plumb@v0.1.0 plumb config --check`.

## The service layout

`service-layout.toml` at the target repo root places each service at its repo path, names the
composition root and records each exemption with its reason. It is target-owned.

```toml
root_package = "sandbox"

[layers]                      # each layer's container, directly under root_package
Client = "sandbox.clients"
Manager = "sandbox.managers"
Engine = "sandbox.engines"
ResourceAccess = "sandbox.access"
Utility = "sandbox.utilities"

[composition_root]            # the one standing exemption: it imports every implementation
package = "sandbox.composition"
reason = "..."

[services.OrderingManager]
layer = "Manager"
package = "sandbox.managers.ordering"
contract = "sandbox.managers.ordering.contract"   # every layer but Client

[exemptions.<name>]           # optional; each needs a reason
package = "sandbox.<package>"
reason = "..."
```

## What plumb generates

Composition rules (DB-D19, DB-D20), for every service:
- no calls up (composition root, Client, Manager, Engine, ResourceAccess, Utility), exhaustive,
  so a package directly under the root that isn't a layer fails;
- Clients call Managers only;
- no Manager → Manager, except a declared queued call (`<name> (queued)`), which may import
  only the callee's contract module;
- no Engine → Engine, no ResourceAccess → ResourceAccess.

The allow-list (DB-D22), for each service B with a declaration:
- `B contract: declared callers only`: B's contract module is importable only by services whose
  `Calls` lists B, by B's own package, the composition root and the exemptions;
- `B implementation: composition root only`: the rest of B's package is importable only by B,
  the composition root and the exemptions. It protects the whole package and ignores imports
  of the contract module, so a new implementation module needs no regeneration.

An allow-list fails closed: a package the layout doesn't list is never an allowed importer.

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
  committed allow-list rules, so the config check passes for it until the document is
  cleared again. Declarations of its callees come from cleared documents only.
- **Layers.** The design document is authoritative for the layer of any service it names; the
  layout's layer applies to rules-only services. plumb fails if the two disagree (T2-D3).
- **Its own reader.** plumb reads only the front matter, Services and Increments, and fails on
  anything it can't read (T2-D10: version 2 only). It doesn't import design-to-board's reader:
  that lives in another repo and trust domain, changes with design-to-board's checks, and
  validates far more than plumb needs. design-to-board runs the format's checks before a
  document is cleared.
- **Only the generator reads documents.** The import-direction check reads only the generated
  config and the code (T2-D2, framing (b)).
- **The comment above each service's rules names the service only.** A service moving between
  documents, or between cleared and revising, changes no text unless a rule changes.

## Develop

```
uv sync
uv run pytest -q
uv run ruff check && uv run ruff format --check
uv run lint-imports            # plumb's own layers: cli -> manager -> engines -> access
```

`tests/fixtures/target` is a copy of the sandbox skeleton (`quiet-development/squadra-sandbox`)
with its configs generated by plumb. After a change to what plumb generates, run
`uv run plumb config --root tests/fixtures/target`.
