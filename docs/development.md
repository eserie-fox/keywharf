# Development

## Prerequisites

- Python 3.11+
- system `git`
- GitPython 3.1.59+ within the supported 3.x series, installed as a runtime dependency
- `uv` for Makefile commands and CI-parity local checks

Typical setup:

```bash
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
```

## Repository Layout

- `src/keywharf/`: package source
- `src/keywharf/commands/`: Typer command adapters
- `src/keywharf/config/`: formal config loading and resolution
- `src/keywharf/config_defaults/`: package-shipped JSON defaults
- `src/keywharf/templates/`: package-shipped JSON and Jinja resources
- `src/keywharf/services/`: workflow logic
- `src/keywharf/storage/`: file/state/git persistence helpers
- `src/keywharf/ssh_config/`: SSH parse/build/render logic
- `src/keywharf/runtime/`: workspace discovery helpers
- `docs/`: project docs
- `tests/`: test suite

## Running

From source:

```bash
PYTHONPATH=src python -m keywharf --help
```

Installed entrypoint:

```bash
keywharf --help
```

## Tests

Run the full suite:

```bash
pytest
```

Run the project quality gate:

```bash
make check
```

The quality gate runs Ruff formatting checks, Ruff lint checks, and pytest. Ruff is configured
in `pyproject.toml` for Python 3.11, 100-column lines, import sorting, Python upgrade checks,
Bugbear checks, and Ruff-specific checks.

Current coverage includes:

- CLI help/version and final command set
- config defaults loading and deep-merge contract
- runtime path resolution and workspace discovery
- package-resource-driven `init`
- package `.j2` loading and rendering
- repo host/endpoint/auth CRUD
- state persistence
- validation and selector stability
- render no-write behavior
- apply orchestration and safety guards
- include detection/installation
- privilege helper and sudo re-exec flow
- local-only GitPython clone, fast-forward, linked-worktree, and error-boundary behavior
- thin import surfaces

## Config Development Rules

Manager config follows the formal runtime config pattern:

- defaults live in package JSON resources
- file or mapping input is override only
- merge happens before validation
- runtime path resolution is explicit and separate

Do not reintroduce:

- hard-coded operational defaults scattered across model fields
- runtime path expansion during raw config load
- repo-root example config directories
- alternate env vars, markers, package names, or other naming shims

## Template Rules

- JSON package resources hold formal defaults and structured starter data
- `.j2` resources are only for text scaffolding
- `importlib.resources` and package loaders must work in editable installs and built distributions

## Command And Service Boundaries

- keep CLI modules thin
- keep privilege checks centralized
- keep services free of Rich/Typer concerns
- keep storage free of CLI concerns
- keep the main SSH config outside normal write paths
- keep host/endpoint/auth editing limited to the host repo unless a later phase explicitly expands that scope

## Packaging

- all metadata and dependencies live in `pyproject.toml`
- version comes from `keywharf.version.__version__`
- runtime metadata keeps the security-sensitive `GitPython>=3.1.59,<4` constraint
- package resources ship through setuptools package-data rules
- root package `__init__.py` stays intentionally thin and does not re-export version or service symbols

## Release Notes

- `CHANGELOG.md` remains the canonical project change log
- starting from `1.0.2`, publish per-version notes under `docs/release-notes/`
- keep `CHANGELOG.md` and `docs/release-notes/<version>.md` aligned for each release

## Hygiene

Keep generated noise out of the repository:

- `__pycache__/`
- `.pytest_cache/`
- `*.egg-info/`
- `build/`
- `dist/`

## Explicit SSH Name Verification

Run `uv run pytest tests/test_aliases.py tests/test_multiple_selections.py` for CLI CRUD, v2 state,
reparsed privilege retries (without executing sudo), ownership
round trips, disjoint name changes, and managed replacement failure safety. The disposable CLI flow
creates a shell, adds endpoint/authentication, selects both names, renders/applies, inspects status,
switches to alias-only and a disjoint alias, reapplies, then deselects and clears with `--allow-empty`.

Keep tests independent of terminal layout, prompt ordering, and keystroke sequences. Exercise
selection logic through its service boundary. Check persisted state, parsed JSON, and effective
SSH configuration. Keep error paths covered by checking for side effects and structured errors.

Comment fidelity, reserved-prefix validation/repair, and unchanged-apply regressions:
`uv run pytest tests/test_comments.py`.

The optional OpenSSH test uses `ssh -G -F <temporary-config> <name>` for both enabled names and
compares hostname, port, user, and identity path. It uses a documentation-only literal IP and no
executable/network-dependent directives. If `ssh` is unavailable, pytest reports an explicit skip.
Core parser, selection, and apply tests do not depend on this optional integration check.

Run `uv run mypy src/keywharf` in addition to `make check`; CI requests type checking through the
shared workflow. The configured CI matrix is Linux Python 3.11/3.13, Windows Python 3.11, and macOS
Python 3.11. A local Linux pass does not establish results on the other platforms.

For packaging checks, build both sdist and wheel, install the wheel into an isolated environment,
and run initialization outside the source checkout. Verify package JSON/Jinja resources, v2 initial
state, and CLI help. Redirect `ssh_dir`, host repo, state, managed config, and managed keys into a
temporary workspace and always pass its explicit path. Check that multiple selections survive a
round trip and removing one leaves the other usable. Never discover a real workspace or SSH directory.
