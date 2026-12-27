# CLI

## Root Options

- `--config <path>`: explicit manager config file
- `--workspace <path>`: explicit workspace root
- `--version`

Use `--workspace` for the normal workspace layout. Use `--config` when the config file lives in a custom location under that workspace.

## Recommended Workflow

Create one named workspace:

```bash
keywharf init <workspace_name> [--directory <base_dir>]
```

If you already have a host repo remote URL:

```bash
# edit <path>/config.json and set host_repo_remote_url
keywharf --workspace <path> repo sync
keywharf --workspace <path> repo host list
```

High-frequency read-only convenience views are also available:

```bash
keywharf --workspace <path> list repo
keywharf --workspace <path> show repo <server>
keywharf --workspace <path> list local
keywharf --workspace <path> show local <server>
```

If you are starting from scratch:

```bash
keywharf --workspace <path> repo init
keywharf --workspace <path> repo host add <server>
keywharf --workspace <path> repo host endpoint add <server> <endpoint> --hostname <host>
keywharf --workspace <path> repo host auth add <server> <auth> --user <user> --identity-file keys/<id_file>
```

`keywharf init` creates `<path>/repo` as the workspace's one host repo directory. It is empty until you run `repo init`.

Then continue with the normal selection/apply flow:

```bash
keywharf --workspace <path> select <server>
# or pass stable names explicitly:
# keywharf --workspace <path> select <server> --endpoint <name> --auth <name>
keywharf --workspace <path> validate
keywharf --workspace <path> render
keywharf --workspace <path> apply
keywharf --workspace <path> install-include
```

`select` still accepts explicit `--endpoint` and `--auth` stable names. If one side has a single candidate, it is selected automatically. If one side has multiple candidates, `select` prompts in an interactive terminal and fails fast in noninteractive environments until you pass the stable name explicitly. Local state keeps name-based selectors; singleton selections may leave `endpoint_name` or `authentication_name` as `null`.

## Commands

| Command | Purpose | Writes |
| --- | --- | --- |
| `init` | create the workspace skeleton from package resources, including an empty `repo/` directory | yes |
| `repo init` | bootstrap a local-first host-repo skeleton inside `<workspace>/repo` | yes |
| `repo sync` | clone or sync the configured host repo into `<workspace>/repo` | yes |
| `repo host list/show` | inspect host shells in the host repo | no |
| `list repo`, `show repo <server>` | convenience read-only facade for `repo host list/show`; here `repo` means host definitions | no |
| `repo host add/update/remove` | edit host-level fields only | yes |
| `repo host endpoint list/show` | inspect named endpoint options for one host | no |
| `repo host endpoint add/update/remove` | edit endpoint options only | yes |
| `repo host auth list/show` | inspect named authentication options for one host | no |
| `repo host auth add/update/remove` | edit authentication options only | yes |
| `select` | reselect a server interactively or specify a group by name | yes |
| `deselect` | remove one enabled SSH name or all selections for a server | yes |
| `validate` | validate config, host repo, state, and include warnings | no |
| `render` | preview the desired managed SSH config | no |
| `apply` | validate, render, copy keys, replace managed config | yes |
| `local list/show` | inspect state versus current managed output | no |
| `list local`, `show local <server>` | convenience read-only facade for `local list/show` | no |
| `install-include` | install or preview the `Include` line in the main SSH config | yes |

Canonical paths remain primary:

- `repo host list` and `repo host show <server>`
- `local list` and `local show <server>`

Convenience boundary:

- facade targets are only `repo` and `local`
- no `list/show` convenience facade for `endpoint` or `auth`
- no convenience facade for add/update/remove/edit operations

## JSON Output

Structured `--json` output is available on:

- `validate`
- `render`
- `apply`
- `repo host list`
- `repo host show`
- `list repo`
- `show repo`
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
- `local list`
- `local show`
- `list local`
- `show local`

## Exit Codes

- `0`: success
- `1`: validation failure or operation failure
- `2`: CLI or config assembly error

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

Behavior:

- writable paths run normally without sudo
- unwritable paths fail fast with explicit path-based reasons
- `--sudo` re-execs the full command through `sudo`

## Safety Notes

- `render` never writes files
- `apply --dry-run` never writes files
- `install-include --dry-run` never writes files
- `apply` refuses to clear a non-empty managed config when state is empty unless `--allow-empty` is set
- `repo host ...` edits only the host repo config and never auto-pushes git changes
- `repo host add` creates a host shell only; add endpoint/auth options separately before selecting it
- `validate` reports every incomplete host shell in the repo at once
- `render` and `apply` require only selected hosts to be complete
- `repo init` never runs `git init`, creates `.git`, runs `git remote add`, `commit`, or `push`
- if you want `<workspace>/repo` to become a real git repository, do that yourself after `repo init`
- `repo sync` requires the configured URL to equal `origin`, uses a fast-forward-only pull, and never commits, pushes,
  resets, stashes, cleans, or changes remotes
- GitPython drives the required system Git executable, so system credential helpers and SSH settings still apply
- normal commands do not rewrite the main SSH config

## Selecting local SSH names

`select <query>` searches canonical server names and endpoint hostnames. The first nonempty
tier wins. Exact canonical names come first, followed by exact endpoint hostnames, then substring
matches in either field. Matching ignores case and outer query whitespace. Each matching server
appears once. A terminal lets you choose among matches. In a script, pass a more specific query.

For example, `select node-01` can find `demo-node-01`. Giving a connection the local name `dev`
lets you run `ssh dev`. It does not add `dev` to the shared repository or the search index.
Finding a host by its endpoint hostname does not choose that endpoint.

### Select a complete set in a terminal

Run `keywharf select demo-node-01`. Start fresh each time, even if the server already has
several connections.

1. Choose an endpoint and authentication. Single options are automatic.
2. Enter local SSH names for this connection, separated by spaces. For example, enter
   `demo-node-01 dev` to use both names. The first connection defaults to the canonical name.
3. Add another connection to choose its endpoint, authentication and names, or finish.

If you pass `--endpoint` or `--auth` without `--name`, that option applies to all groups in this
session. The client never infers an endpoint or authentication from the spelling of a name.

Keywharf lists omitted names and asks before removing them. Cancelling, declining, or failing
validation leaves the old state intact. Only this host's selections are replaced, in one write.
Use `deselect demo-node-01` to remove every group. Review `render` and run `apply` to change SSH.
Clearing the final managed block requires `apply --allow-empty`.

### Explicit selections and scripts

Repeated `--name` values define one group. With one existing group, they replace its enabled set.
Without a terminal or `--name`, the first selection enables the canonical name. Reselecting a
single group preserves its names. Multiple existing groups require an explicit name set in scripts.
Ambiguous endpoint or authentication choices require the corresponding flag.

Declare the connection options in the host repo first. Each local group generates one SSH block.

```bash
keywharf select demo-node-01 --name demo-node-01 --name dev --endpoint direct --auth developer
keywharf select demo-node-01 --add --name alternate --endpoint second --auth developer
keywharf local show demo-node-01 --json
keywharf render
keywharf apply
```

- `--add` requires at least one explicit `--name`. Use new local names.
  Repeating the exact same selection is safe. Any other overlap fails before the state write.
- With several groups in a script, specify every name in one group without `--add` to update its
  endpoint or authentication. Omitting the names or combining names across groups fails.
- `deselect demo-node-01 --name alternate` drops one name. An empty group disappears.
  `deselect demo-node-01` removes all groups for this server. Run `apply` to update the fragment.
- `local list` reports one status per block. `local show <server> --json` returns `server_name`
  and a `blocks` array, even for one block. Each entry includes `desired_block` and `current_block`.

### Ownership and uniqueness

Names are local to this workspace. Use literal names unique across all enabled groups,
ignoring case. Each canonical `ServerName` is reserved for its own host, even if unselected.
The canonical name is optional in the generated SSH block.

Management commands (`repo host ...`, `local show`, `deselect`, and their facades) require the
canonical `ServerName`. Local `selection` JSON includes `host_names`. Rendered, current and
desired SSH objects carry both `server_name` and `host_names`.

See [configuration](configuration.md#state-upgrade-and-coordinated-rollout) for workspace
requirements, state writes, and canonical renames.
