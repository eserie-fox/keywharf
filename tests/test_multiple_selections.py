"""Multiple independent connections for a single canonical host."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest
from typer.testing import CliRunner

from keywharf.cli import app
from keywharf.domain.errors import KeywharfError
from keywharf.domain.models import LocalState, SelectedHostState
from keywharf.services.apply import apply_selected_state
from keywharf.services.host_definitions import load_host_definition_map
from keywharf.services.local_view import list_local_statuses
from keywharf.services.render import render_selected_state
from keywharf.services.selections import replace_host_selections
from keywharf.services.validate import validate_workspace
from keywharf.ssh_config.parser import parse_ssh_config
from keywharf.storage.state_store import load_state
from tests.support import load_config, make_workspace, read_json, write_json, write_manager_config


@pytest.fixture
def setup(tmp_path):
    root = make_workspace(tmp_path)
    path = write_manager_config(
        root / "config.json",
        host_repo_path="%{WORKSPACE}/repo",
        ssh_dir="%{WORKSPACE}/ssh",
        managed_config_path="%{WORKSPACE}/ssh/managed/config",
        managed_keys_dir="%{WORKSPACE}/ssh/managed/keys",
        state_path="%{WORKSPACE}/state/state.json",
    )
    config = load_config(path, workspace_root=root)
    repo = config.host_repo_path
    (repo / "keys").mkdir(parents=True)
    for user in ("alice", "bob"):
        (repo / "keys" / user).write_text(f"Synthetic fixture {user}")
    write_json(
        repo / "config.json",
        [
            {
                "ServerName": "node",
                "Endpoint": [
                    {"EndPointName": "first", "HostName": "192.0.2.10", "Port": 22},
                    {"EndPointName": "second", "HostName": "192.0.2.20", "Port": 2200},
                ],
                "Authentication": [
                    {"AuthenticationName": name, "User": name, "IdentityFile": "keys/" + name}
                    for name in ("alice", "bob")
                ],
            }
        ],
    )
    runner = CliRunner()

    def cli(*args, ok=True):
        result = runner.invoke(app, ["--workspace", str(root), *args])
        assert result.exit_code == 0 if ok else result.exit_code != 0, result.output
        return result.output

    cli(
        "select",
        "node",
        "--name",
        "dev",
        "--name",
        "node",
        "--endpoint",
        "first",
        "--auth",
        "alice",
    )
    return config, cli


ADD = ("select", "node", "--add", "--name", "alternate", "--endpoint", "second", "--auth", "alice")


def test_add_apply_inspect_and_retire_one_route(setup):
    config, cli = setup
    assert read_json(config.state_path)["version"] == 2
    cli(*ADD)
    saved = config.state_path.read_bytes()
    cli(*ADD)
    assert config.state_path.read_bytes() == saved
    assert read_json(config.state_path)["version"] == 2
    assert len(load_state(config).for_server("node")) == 2
    assert validate_workspace(config).ok
    preview = render_selected_state(config)
    assert len(preview.planned_key_copies) == 1
    blocks = parse_ssh_config(preview.content)
    assert [(b.server_name, b.host_names, b.endpoint.port) for b in blocks] == [
        ("node", ["alternate"], 2200),
        ("node", ["node", "dev"], 22),
    ]
    assert blocks[0].authentication.identity_file == blocks[1].authentication.identity_file
    assert not config.managed_config_path.exists()
    cli("apply")
    assert render_selected_state(config).in_sync
    assert not apply_selected_state(config).changed
    for command in [("local", "show"), ("show", "local")]:
        result = json.loads(cli(*command, "node", "--json"))
        assert [b["status"] for b in result["blocks"]] == ["applied", "applied"]
        assert all(b["desired_block"] == b["current_block"] for b in result["blocks"])
    assert config.state_path.read_bytes() == saved
    cli("deselect", "node", "--name", "alternate")
    assert {s.status for s in list_local_statuses(config)} == {"applied", "orphaned"}
    assert not render_selected_state(config).planned_key_deletes
    cli("apply")
    assert (config.managed_keys_dir / "node/alice").is_file()
    assert load_state(config).get("node").host_names == ["node", "dev"]
    cli(*ADD)
    cli("apply")
    cli("deselect", "node")
    assert not load_state(config).selected_hosts
    assert render_selected_state(config).orphaned_hosts == ["node"]
    cli("apply", "--allow-empty")
    assert not (config.managed_keys_dir / "node/alice").exists()


def test_change_auth_on_just_one_selection(setup):
    config, cli = setup
    cli(*ADD)
    cli("apply")
    cli("select", "node", "--name", "alternate", "--endpoint", "first", "--auth", "bob")
    statuses = list_local_statuses(config)
    assert {s.selection.authentication_name: s.status for s in statuses} == {
        "alice": "applied",
        "bob": "pending",
    }
    cli("apply")
    assert {p.name for p in (config.managed_keys_dir / "node").iterdir()} == {"alice", "bob"}
    cli("deselect", "node", "--name", "dev")
    assert {tuple(s.host_names) for s in load_state(config).for_server("node")} == {
        ("node",),
        ("alternate",),
    }
    cli("deselect", "node", "--name", "alternate")
    assert [p.name for p in render_selected_state(config).planned_key_deletes] == ["bob"]


def test_actual_ssh_resolves_each_name_without_network(setup):
    ssh = shutil.which("ssh")
    if ssh is None:
        pytest.skip("OpenSSH unavailable")
    config, cli = setup
    cli(*ADD)
    cli("select", "node", "--add", "--name", "audit", "--endpoint", "first", "--auth", "bob")
    cli("apply")
    for name, address, port, user in [
        ("node", "192.0.2.10", "22", "alice"),
        ("dev", "192.0.2.10", "22", "alice"),
        ("alternate", "192.0.2.20", "2200", "alice"),
        ("audit", "192.0.2.10", "22", "bob"),
    ]:
        resolved = subprocess.run(
            [ssh, "-G", "-F", str(config.managed_config_path), name],
            capture_output=True,
            text=True,
            check=True,
        )
        fields = dict(line.split(" ", 1) for line in resolved.stdout.splitlines() if " " in line)
        assert (fields["hostname"], fields["port"], fields["user"]) == (address, port, user)
        assert fields["identityfile"].replace("\\", "/").endswith("/node/" + user)


@pytest.mark.parametrize(
    "args",
    [
        ("select", "node", "--add"),
        ("select", "node"),
        ("select", "node", "--name", "dev"),
        ("select", "node", "--add", "--name", "dev"),
        ("select", "node", "--add", "--name", "bad*"),
        ("select", "node", "--name", "dev", "--name", "alternate"),
        ("select", "node", "--add", "--name", "alternate", "--name", "audit"),
    ],
)
def test_ambiguous_changes_preserve_state(setup, args):
    config, cli = setup
    cli(*ADD)
    before = config.state_path.read_bytes()
    cli(*args, "--endpoint", "first", "--auth", "bob", ok=False)
    cli("deselect", "node", "--name", "audit", ok=False)
    assert config.state_path.read_bytes() == before


@pytest.mark.parametrize(
    "entries",
    [
        None,
        [{}],
        [{"server_name": "node", "host_names": []}],
        [
            {"server_name": "node", "host_names": ["dev"]},
            {"server_name": "node", "host_names": ["DEV"]},
        ],
        [
            {"server_name": "node", "host_names": ["dev"]},
            {"server_name": "other", "host_names": ["dev"]},
        ],
        [
            {"server_name": "node", "host_names": ["dev"]},
            {"server_name": "NODE", "host_names": ["audit"]},
        ],
        [{"server_name": "node", "selections": [{"host_names": ["dev"]}]}],
    ],
)
def test_invalid_groups_fail_at_input(entries):
    with pytest.raises(ValueError):
        LocalState.from_dict({"version": 2, "selected_hosts": entries})


def test_state_uses_one_flat_entry_per_block(setup):
    config, cli = setup
    cli(*ADD)
    rows = read_json(config.state_path)["selected_hosts"]
    assert [(row["server_name"], row["host_names"], row["endpoint_name"]) for row in rows] == [
        ("node", ["alternate"], "second"),
        ("node", ["node", "dev"], "first"),
    ]


def test_distinct_sources_must_not_overwrite_shared_target(setup):
    config, cli = setup
    cli("apply")
    repo = config.host_repo_path
    before = config.managed_config_path.read_bytes()
    (repo / "other").mkdir()
    (repo / "other/alice").write_text("Different synthetic key")
    defs = read_json(repo / "config.json")
    defs[0]["Authentication"][1]["IdentityFile"] = "other/alice"
    write_json(repo / "config.json", defs)
    cli("select", "node", "--add", "--name", "audit", "--endpoint", "first", "--auth", "bob")
    assert not validate_workspace(config).ok
    current = load_state(config).for_server("node")
    state_before = config.state_path.read_bytes()
    with pytest.raises(KeywharfError):
        replace_groups(config, current)
    assert config.state_path.read_bytes() == state_before
    with pytest.raises(KeywharfError, match="Different identity files"):
        apply_selected_state(config)
    assert config.managed_config_path.read_bytes() == before
    assert (config.managed_keys_dir / "node/alice").read_text() == "Synthetic fixture alice"


def replace_groups(config, groups, *, previous=None):
    replace_host_selections(
        config,
        load_host_definition_map(config),
        server_name="node",
        previous=load_state(config).for_server("node") if previous is None else previous,
        selections=groups,
    )


def test_reselect_replaces_only_one_owner_and_preserves_shared_options(setup):
    config, cli = setup
    repo = config.host_repo_path / "config.json"
    definitions = read_json(repo)
    peer = {**definitions[0], "ServerName": "other"}
    write_json(repo, [*definitions, peer])
    cli("select", "other", "--endpoint", "second", "--auth", "bob")
    cli(*ADD)
    cli("apply")
    original_repo = repo.read_bytes()
    original_output = config.managed_config_path.read_bytes()
    other = load_state(config).get("other")

    # Swap endpoints, regroup names and omit "dev" in a single replacement.
    requested = [
        SelectedHostState("node", ["node", "audit"], "second", "alice"),
        SelectedHostState("node", ["alternate"], "first", "bob"),
    ]
    replace_groups(config, requested)
    assert load_state(config).get("other") == other
    assert config.managed_config_path.read_bytes() == original_output
    assert repo.read_bytes() == original_repo
    blocks = parse_ssh_config(render_selected_state(config).content)
    assert {
        tuple(h.host_names): (h.endpoint.port, h.authentication.user)
        for h in blocks
        if h.server_name == "node"
    } == {("node", "audit"): (2200, "alice"), ("alternate",): (22, "bob")}

    replace_groups(config, [requested[1]])
    assert load_state(config).for_server("node") == [requested[1]]
    replace_groups(config, [])
    assert load_state(config).selected_hosts == [other]


@pytest.mark.parametrize(
    "invalid",
    [
        SelectedHostState("node", ["dev"], "second", "bob"),
        SelectedHostState("node", ["DEV"], "second", "bob"),
        SelectedHostState("node", ["audit"], "missing", "bob"),
        SelectedHostState("node", ["audit"], "second", "missing"),
        SelectedHostState("other", ["audit"], "second", "bob"),
    ],
)
def test_invalid_second_group_leaves_all_prior_selections_intact(setup, invalid):
    config, cli = setup
    cli(*ADD)
    before = config.state_path.read_bytes()
    with pytest.raises(KeywharfError):
        replace_groups(config, [SelectedHostState("node", ["dev"], "first", "alice"), invalid])
    assert config.state_path.read_bytes() == before


def test_reselection_rejects_stale_snapshot(setup):
    config, cli = setup
    original = load_state(config).for_server("node")
    cli(*ADD)
    before = config.state_path.read_bytes()
    with pytest.raises(KeywharfError):
        replace_groups(config, [], previous=original)
    assert config.state_path.read_bytes() == before


def test_arbitrary_names_do_not_select_or_constrain_an_endpoint(setup):
    config, cli = setup
    repo = config.host_repo_path / "config.json"
    before = repo.read_bytes()
    replace_groups(
        config,
        [
            SelectedHostState("node", ["console", "work-frp"], "first", "bob"),
            SelectedHostState("node", ["direct"], "second", "alice"),
        ],
    )
    cli("apply")
    blocks = parse_ssh_config(config.managed_config_path.read_text())
    assert {tuple(h.host_names): (h.endpoint.port, h.authentication.user) for h in blocks} == {
        ("console", "work-frp"): (22, "bob"),
        ("direct",): (2200, "alice"),
    }
    assert repo.read_bytes() == before
    assert validate_workspace(config).ok


def test_local_names_are_unique_across_selected_hosts(setup):
    config, cli = setup
    repo = config.host_repo_path / "config.json"
    definitions = read_json(repo)
    write_json(repo, [*definitions, {**definitions[0], "ServerName": "peer"}])
    before = config.state_path.read_bytes()
    cli("select", "peer", "--name", "DEV", "--endpoint", "first", "--auth", "bob", ok=False)
    assert config.state_path.read_bytes() == before
