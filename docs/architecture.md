# Architecture

## Layers

`keywharf` keeps the runtime split into explicit layers:

- `commands`: Typer adapters only. They parse CLI options, format terminal/JSON output, run sudo re-exec, and map failures to exit codes.
- `config`: formal manager-config schema, defaults loading, deep merge, and runtime resolution.
- `services`: workflow orchestration for `init`, `repo init`, `repo sync`, `select`, `validate`, `render`, `apply`, include installation, local views, and host/endpoint/auth editing.
- `storage`: JSON/file I/O, GitPython-backed system-Git sync, state persistence, managed-file writes, and host repo
  config writes.
- `ssh_config`: low-level parse/build/render logic for managed SSH host blocks.
- `runtime`: workspace discovery and `%{WORKSPACE}` token handling.
- `domain`: host repo models, local state models, SSH host value objects, result types, and project-specific errors.

Dependency direction stays one-way:

- `commands` -> `services`, `config`, `domain`
- `services` -> `storage`, `ssh_config`, `config`, `domain`
- `storage` -> `config`, `domain`
- `config` -> `runtime`
- `ssh_config` -> `domain`

Package `__init__.py` files stay intentionally thin and do not re-export internal implementation.

## Data Flow

Steady-state workflow:

1. `init` creates a workspace skeleton from package resources, including an empty `repo/` directory
2. `repo init` optionally bootstraps a local-first host repo skeleton inside that one workspace repo directory
3. `repo sync` clones or updates the host repo in that same directory
4. `repo host ...` edits host shells, endpoint options, and authentication options in the host repo `config.json`
5. `select` / `deselect` mutate `state_path`
6. `validate` checks manager config, host repo config, state, and include presence
7. `render` resolves state into desired `SSHHostConfig` objects and managed config text
8. `apply` copies required keys, atomically replaces `managed_config_path`, then removes stale managed keys
9. `install-include` explicitly wires the managed fragment into the main SSH config

This keeps:

- desired state separate from rendered output
- rendered output separate from filesystem mutation
- the main SSH config outside normal write paths
- repo-wide completeness checking in `validate`
- selected-host usability checks in `select`, `render`, and `apply`

## Ownership Boundary

`keywharf` owns only:

- `state_path`
- `managed_config_path`
- `managed_keys_dir`

`keywharf` does not own the user's whole SSH world. Normal commands never rewrite `~/.ssh/config`; only `install-include` may append one minimal include block.

## Formal Config And Templates

Manager config follows one fixed contract:

1. load package defaults from `config_defaults/manager.json`
2. deep-merge file or mapping overrides
3. validate with Pydantic v2
4. resolve runtime paths separately

Template roles are split on purpose:

- JSON package resources provide formal defaults and starter state
- `.j2` package resources provide text scaffolding only

The managed SSH config itself remains structure-driven code, not a Jinja template.

## Privilege Model

Mutating commands share one privilege path:

1. build a canonical CLI invocation
2. re-exec through `sudo` when `--sudo` is requested
3. otherwise run a fail-fast preflight against concrete target paths
4. abort early with retry guidance when privileges are insufficient

This logic is centralized in `commands/_invocation.py`, `commands/_privilege.py`, and service-level analyzers.

## Git boundary

`repo sync` uses GitPython's repository and remote object APIs while retaining the system Git executable. Repository
objects are closed explicitly at the storage boundary. Clone options are fixed and safe, existing repositories must be
the exact configured worktree root, and `origin` must exactly match `host_repo_remote_url`. Pull remains
fast-forward-only. Keywharf relies on the user's Git credential helpers and SSH configuration and never commits, pushes,
stashes, resets, cleans, or changes remotes.

## Canonical Identity and Enabled Names

`HostDefinition.server_name` owns a host and its managed keys. `aliases` declares available
SSH names. `SelectedHostState.host_names` is a required explicit subset; `SSHHostConfig` carries
both `server_name` and `host_names` structurally. Never infer canonical identity from the first
emitted name, human comments, key filenames, or overlap with current selections.

The domain validates literal names, strict lists, and deterministic enabled-set ordering. Services
validate the case-insensitive repository namespace before resolution or writes, including unselected
shells. Completeness remains separate: `validate` checks all definitions; render/apply require
selected definitions to be complete. CRUD preserves shared arrays and aliases on unrelated edits.

The shared definition has independent lists of names, endpoints, and authentication options.
Only a client's selection associates a group of names with an endpoint and authentication.
Interactive selection collects new groups from the definition. Previous choices provide removal
warnings and a check for state changes during prompting. The service verifies the complete set
and replaces that owner's rows together. It leaves other owners and managed artifacts alone.

Each flat v2 state entry describes one desired block. A canonical owner can repeat. An enabled SSH
name can belong to only one block. State and managed fragments both enforce this invariant. Every
`Host` directive must carry explicit `# keywharf-owner: <ServerName>` metadata. The parser separates
that metadata from human comments. Local status pairs identical owner and name sets first. When
exactly one unmatched desired and one unmatched current block remain for a server, they represent
a pending change. Other unmatched current blocks are orphaned.

Key targets remain `<managed_keys_dir>/<ServerName>/<source-basename>`. Validation and rendering
check that each target has one source. Sharing a target requires only one copy. A key stays until
its last reference disappears. Apply copies required keys, atomically replaces the managed
fragment, then cleans stale keys. Empty-state protection and `--allow-empty` still apply.

## Host Discovery Boundary

`select` first resolves a query into one canonical `ServerName`, then runs the existing enabled-name,
endpoint, authentication, validation, and state-write procedure. Search input is never persisted or
used for ownership. Resolving a query does not enable an alias, infer an endpoint from a matching
address, or repair stale selections. Other management commands and state resolution stay canonical.

`services/host_search.py` is a pure search over the validated canonical definition map. For each
host it finds the best matching tier: exact declared name, exact endpoint hostname, then all
substring matches across names/hostnames. The CLI guide defines the full matching contract. Search
returns canonical spelling, with one candidate per host in stable name order. Endpoint addresses
need not be unique; declared names retain the existing case-insensitive namespace constraint.

The CLI owns zero/one/many candidate handling: report no match, accept one candidate, or prompt for
one host using the existing numbered-choice helper. Without a terminal, ambiguity reports candidates
and requires a more specific query. Cancellation and errors precede the existing final save. No
search indexes, additional state schema, fuzzy dependencies, or changes to render/apply are needed.

## Human Comment Boundary

`domain/comments.py` owns comment normalization and the reserved ownership-prefix policy. Models
normalize LF/CRLF and outer whitespace without discarding interior lines; parser accumulation and
serialization use the same representation. Structural repository validation checks every comment
with host/option context before persistence. Loading keeps forbidden comments available for explicit
CRUD repair; rendering independently checks the policy for callers that bypass repository services.

Apply's materialization decision compares fragment text, not only parsed semantic equality. The
managed applier validates before skipping an identical fragment, using the storage reader's newline
normalization. Required key copies precede fragment replacement. Cleanup follows a successful
validation and write or a verified no-op.
