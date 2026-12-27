# keywharf

`keywharf` is a Python 3.11+ CLI for selecting SSH hosts from a host repo into a local desired state, then materializing only manager-owned SSH artifacts.

It manages only:

- one explicit local state file
- one managed SSH config fragment
- one managed key directory

It does not take over the user's whole `~/.ssh/config`. Only `install-include` may minimally append one `Include` block to the main SSH config.

## Recommended Workflow

Create one named workspace:

```bash
keywharf init demo --directory ~
```

If you already have a host repo remote URL:

```bash
# edit ~/demo/config.json and set host_repo_remote_url
keywharf --workspace ~/demo repo sync
keywharf --workspace ~/demo repo host list
keywharf --workspace ~/demo repo host show demo
```

`repo sync` uses GitPython as an object interface to the required system Git executable. The configured `origin` URL
must exactly match `host_repo_remote_url`; synchronization clones or pulls fast-forward-only and never commits, pushes,
stashes, resets, cleans, or rewrites history. System credential helpers, the SSH agent, SSH configuration, and
`known_hosts` remain authoritative.

High-frequency read-only convenience views are also available:

```bash
keywharf --workspace ~/demo list repo
keywharf --workspace ~/demo show repo demo
keywharf --workspace ~/demo list local
keywharf --workspace ~/demo show local demo
```

If you are starting from scratch:

```bash
keywharf --workspace ~/demo repo init
keywharf --workspace ~/demo repo host add demo --comment "demo host"
keywharf --workspace ~/demo repo host endpoint add demo public --hostname demo.example.com --comment "public endpoint"
keywharf --workspace ~/demo repo host auth add demo home --user fox --identity-file keys/id_demo --comment "home key"
```

`keywharf init` creates `~/demo/repo` as the workspace's one host repo directory, but it starts empty. `repo init` writes the host repo skeleton there. `repo host add` creates a host shell only; endpoint and authentication options are added separately by stable name. If you want `~/demo/repo` to become a real git repository, run `git init`, `git remote add`, and `git push` there yourself.

Then continue with normal selection and apply flow:

```bash
keywharf --workspace ~/demo select demo
# or select explicitly by stable name:
# keywharf --workspace ~/demo select demo --endpoint public --auth home
keywharf --workspace ~/demo validate
keywharf --workspace ~/demo render
keywharf --workspace ~/demo apply
keywharf --workspace ~/demo install-include
```

`select` still accepts explicit `--endpoint` and `--auth` stable names. If one side has a single candidate, it is selected automatically. If one side has multiple candidates, `select` prompts in an interactive terminal and fails fast in noninteractive environments until you pass the stable name explicitly. Local state keeps name-based selectors; singleton selections may leave `endpoint_name` or `authentication_name` as `null`.

If the manager config lives outside the default workspace root, use `--config <path>` instead of `--workspace`.

## Canonical Identity and SSH Names

Each `ServerName` owns a host definition and its keys. The host repo lists available SSH names,
endpoints and authentication options independently. Each client combines them locally.

In a terminal, run `keywharf select demo-node-01`. Choose one or more names for a connection,
then choose its endpoint and authentication. Repeat for another group or press Enter to finish.
This replaces that server's entire local selection. If any names would be removed, review the
list and confirm. Run `keywharf apply` when ready to update SSH.

The following explicit commands make `ssh dev` and `ssh alternate` available together in an
initialized workspace. These flags also work in scripts.

```bash
keywharf repo host add demo-node-01 --alias dev --alias alternate
keywharf repo host endpoint add demo-node-01 direct --hostname 192.0.2.10 --port 22
keywharf repo host endpoint add demo-node-01 second --hostname 192.0.2.20 --port 2200
keywharf repo host auth add demo-node-01 developer --user developer
keywharf select demo-node-01 --endpoint direct --auth developer --name demo-node-01 --name dev
keywharf select demo-node-01 --add --name alternate --endpoint second --auth developer
keywharf render
keywharf apply
```

`ssh dev` and `ssh demo-node-01` use the first address on port 22. `ssh alternate` uses the second
address on port 2200. SSH chooses the block by name. Keywharf never probes the network or switches
endpoints. To retire only the second name, run `keywharf deselect demo-node-01 --name alternate`
and review `keywharf render` before applying again.

`select <query>` finds a host by canonical name, alias, or endpoint hostname. Discovery alone never
enables names or chooses an endpoint. Other management commands use the canonical name.
See [selection rules](docs/cli.md#selecting-ssh-names-and-editing-aliases) and
[workspace requirements](docs/configuration.md#state-upgrade-and-coordinated-rollout) before
upgrading an existing workspace.

## Ownership Boundary

`keywharf` manages:

- `state_path`
- `managed_config_path`
- `managed_keys_dir`

`keywharf` does not manage:

- unrelated `Host` entries in the main SSH config
- `Match` blocks
- other `Include` lines
- user comments and ordering in the main SSH config

## Workspace Discovery

Workspace resolution is explicit and predictable:

1. `--workspace`
2. `KEYWHARF_WORKSPACE`
3. auto-search `pwd`, each ancestor, then `~`
4. for each base directory: scan one level of child directories first, then the base directory itself
5. the first directory containing `KEYWHARF_WORKSPACE` wins
6. fail fast with the checked candidate paths listed

`keywharf init <workspace_name>` creates the marker, `config.json`, `state/state.json`, an empty `repo/` directory, and small workspace text files from package resources. It does not touch `~/.ssh` and does not initialize a git repo for you.

## Formal Config And Templates

Manager config is a formal runtime config:

- defaults come from `pkg://keywharf/config_defaults/manager.json`
- file or mapping input is override only
- defaults and overrides are deep-merged before Pydantic v2 validation
- runtime path resolution is separate from raw config loading

Resource roles are intentionally split:

- `config_defaults/*.json`: formal defaults for manager config
- `templates/*.json`: structured starter data such as the empty state file
- `templates/*.j2`: human-facing text templates such as workspace `README.md`, workspace `.gitignore`, and the include block text

## Host Repo CRUD

`repo init` bootstraps a local-first host repo skeleton:

- empty `config.json`
- `keys/`
- `.gitignore`

It writes those files into the workspace's one host repo directory, `%{WORKSPACE}/repo`. It does not run `git init` or create `.git`.

`repo host` edits only the host repo `config.json`:

- `repo host list`
- `repo host show`
- `repo host add`
- `repo host update`
- `repo host remove`
- `repo host endpoint list`
- `repo host endpoint show`
- `repo host endpoint add`
- `repo host endpoint update`
- `repo host endpoint remove`
- `repo host auth list`
- `repo host auth show`
- `repo host auth add`
- `repo host auth update`
- `repo host auth remove`

These commands do not commit, push, run `git init`, or mutate git metadata. They perform structured JSON reads/writes, preserve array order, and revalidate the resulting host set before writing.

Design rules:

- `repo host add` creates a host shell and may set its comment and aliases
- `repo host endpoint ...` manages named endpoint options with `HostName`, optional `Port`, and optional comment
- `repo host auth ...` manages named authentication options with optional `User`, optional `IdentityFile`, and optional comment
- `select` writes name-based endpoint/authentication selectors into local state; singleton selections may leave those fields `null`
- `validate` scans the whole host repo and reports every host shell that is missing endpoint options, authentication options, or both
- `render` and `apply` only require the hosts selected in local state to be complete

`ExtraConfig` is preserved and rendered, but it is not exposed as a CLI editor yet.

Read-only convenience facade (canonical paths stay primary):

- `list repo` -> `repo host list`
- `show repo <server>` -> `repo host show <server>`
- `list local` -> `local list`
- `show local <server>` -> `local show <server>`

Scope boundary:

- convenience targets are only `repo` (host definitions) and `local`
- convenience commands are read-only only
- there is no convenience facade for `repo host endpoint ...`, `repo host auth ...`, or any write operations

## `--sudo`

Mutating commands support `--sudo`:

- `init`
- `repo init`
- `repo sync`
- `select`
- `deselect`
- `apply`
- `install-include`
- `repo host add`
- `repo host update`
- `repo host remove`
- `repo host endpoint add`
- `repo host endpoint update`
- `repo host endpoint remove`
- `repo host auth add`
- `repo host auth update`
- `repo host auth remove`

Privilege handling is centralized:

- normal writable paths run without sudo
- unwritable paths fail fast with concrete path-based reasons
- `--sudo` re-execs the full command through `sudo`

## Installation

```bash
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
pytest
```

Runtime requirements:

- Python 3.11+
- system `git`
- GitPython 3.1.59 or newer within the supported 3.x series (installed with Keywharf)

## Documentation

- [`docs/architecture.md`](docs/architecture.md)
- [`docs/configuration.md`](docs/configuration.md)
- [`docs/cli.md`](docs/cli.md)
- [`docs/development.md`](docs/development.md)
- [`docs/release.md`](docs/release.md)
- [`docs/release-notes/1.0.6.md`](docs/release-notes/1.0.6.md)
- [`CHANGELOG.md`](CHANGELOG.md)
