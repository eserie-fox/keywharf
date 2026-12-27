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

## Selecting SSH Names and Editing Aliases

`select <query>` searches server names, declared aliases, and endpoint hostnames. Matching ignores
case and outer query whitespace. It uses the first nonempty tier: exact server name/alias, exact
endpoint hostname, then all substring matches across all three fields. Prefix matches participate
in the same partial-match tier, so they never hide other substring candidates. Empty queries fail.
Matching several fields/endpoints on the same host still yields one host candidate.

One candidate proceeds to the normal name/endpoint/authentication choices. Multiple candidates
produce a numbered host chooser showing canonical names, aliases, and hostnames in a terminal.
Without a terminal, ambiguity fails with canonical candidates; use one of those names or a more
specific query. No match and cancellation leave state unchanged. Typo matching is not performed.

Discovery only identifies a host: searching an alias does not enable it, and searching an endpoint
hostname does not select that endpoint. Use `--name` and `--endpoint` explicitly as needed:

```bash
keywharf select dev --endpoint direct --auth developer --name demo-node-01 --name dev
# A unique substring works even without a declared short alias:
keywharf select node-01 --endpoint direct --auth developer
```

```bash
keywharf repo host add demo-node-01 --alias dev --alias work
# Add endpoint/authentication options separately; aliases do not complete a host shell.
keywharf select demo-node-01 --endpoint direct --auth developer --name demo-node-01 --name dev
keywharf select demo-node-01 --endpoint direct --auth developer --name dev
keywharf repo host update demo-node-01 --alias dev
keywharf repo host update demo-node-01 --clear-aliases
```

### Select a complete set in a terminal

Run `keywharf select demo-node-01`. Start fresh each time, even if the server already has
several connections. A query such as `keywharf select dev` can find the same server.

1. Choose the names that will share one connection by entering their numbers separated by commas.
2. Choose an endpoint and authentication for this group. Single options are automatic.
3. Choose another group from the remaining names, or press Enter to finish. The original numbers
   stay the same. When no names remain, the selection is complete.

The canonical name is automatic when the host has no aliases. You can fix a stale name by selecting
its replacement from the current definition. The client never infers an endpoint from a name.
If you pass `--endpoint` or `--auth` without `--name`, that option applies to every group you choose.

Keywharf lists omitted names and asks before removing them. Finishing with no names selected
can clear this host after confirmation. Cancelling, declining, or failing validation leaves the
old state intact. Only this host's selections are replaced, in one write. Review `render` and run
`apply` to change SSH. Clearing the final managed block still requires `apply --allow-empty`.

### Explicit selections and scripts

Repeated `--name` values define one group. With one existing group, they replace its enabled set.
Duplicate, malformed, or undeclared names fail before saving. Without a terminal or `--name`, the
first selection enables the canonical name. Reselecting a single group preserves its enabled names.
Multiple existing groups require an explicit name set in scripts. Ambiguous endpoint or authentication
choices require the corresponding flag.

Declare the names and connection options in the host repo first. Each selection creates a separate
SSH block. An alias can use a different address, port, user, or key from the canonical name.

```bash
keywharf select demo-node-01 --name demo-node-01 --name dev --endpoint direct --auth developer
keywharf select demo-node-01 --add --name alternate --endpoint second --auth developer
keywharf local show demo-node-01 --json
keywharf render
keywharf apply
```

- `--add` requires at least one explicit `--name`. All names must be declared and unused.
  Repeating the exact same selection is safe. Any other overlap fails before the state write.
- With several groups in a script, specify every name in one group without `--add` to update its
  endpoint or authentication. Omitting the names or combining names across groups fails.
- `deselect demo-node-01 --name alternate` drops one name. An empty group disappears.
  `deselect demo-node-01` removes all groups for this server. Run `apply` to update the fragment.
- `local list` reports one status per block. `local show <server> --json` returns `server_name`
  and a `blocks` array, even for one block. Each entry includes `desired_block` and `current_block`.

### Editing aliases

On host add, omitted `--alias` means no aliases. On update, omission preserves aliases, repeated
`--alias` replaces them, and `--clear-aliases` empties them. Replacement and clearing conflict.
Failed edits leave the file unchanged. Edits preserve unrelated fields and array order; they do
not alter local state or run `apply`. Removal/rename warnings identify affected local selections.
Other management selectors (`repo host ...`, `local show`, `deselect`, and their facades) require
canonical `ServerName`. Saved selections and render/apply resolution always use canonical identity.

Repo JSON includes `Aliases` when non-empty. Local `selection` JSON includes `host_names`.
Rendered/current/desired SSH objects now use `server_name` and `host_names` instead of the old
single `name` field. Human repo views show available aliases; local views show enabled names.
The read-only convenience facades return the same shapes as their canonical commands. Repeated
`--name` and `--alias` survive sudo reconstruction as separate options.

See [configuration](configuration.md#state-upgrade-and-coordinated-rollout) for workspace
requirements, state writes, and canonical renames.
