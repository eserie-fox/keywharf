"""Explicit SSH names across definition, CLI, state, and managed-file boundaries."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest
from typer.testing import CliRunner

from keywharf.cli import app
from keywharf.domain.errors import KeywharfError
from keywharf.domain.models import HostDefinition, LocalState, SelectedHostState, SSHHostConfig
from keywharf.services.apply import apply_selected_state
from keywharf.services.host_definitions import load_host_definition_map, resolve_selection
from keywharf.services.host_editor import update_host_definition
from keywharf.services.host_search import find_host_candidates
from keywharf.services.local_view import get_local_status, list_local_statuses
from keywharf.services.render import render_selected_state
from keywharf.services.selections import deselect_host, select_host
from keywharf.services.validate import validate_workspace
from keywharf.ssh_config.parser import parse_ssh_config
from keywharf.ssh_config.render import render_ssh_config
from keywharf.storage.state_store import load_state, save_state
from tests.support import load_config, make_workspace, read_json, write_json, write_manager_config

RUNNER = CliRunner()
SERVER = "demo-node-01"


@pytest.fixture
def workspace(tmp_path):
    root = make_workspace(tmp_path)
    write_manager_config(
        root / "config.json",
        host_repo_path="%{WORKSPACE}/repo",
        ssh_dir="%{WORKSPACE}/ssh",
        managed_config_path="%{WORKSPACE}/ssh/managed/config",
        managed_keys_dir="%{WORKSPACE}/ssh/managed/keys",
        state_path="%{WORKSPACE}/state/state.json",
    )
    config = load_config(root / "config.json", workspace_root=root)
    config.host_repo_path.mkdir()
    (config.host_repo_path / "keys").mkdir()
    (config.host_repo_path / "keys/demo_ed25519").write_text("SYNTHETIC TEST KEY\n")
    write_json(config.host_repo_path / "config.json", [definition()])
    return root, config


def definition():
    return {
        "ServerName": SERVER,
        "Aliases": ["work", "dev"],
        "Comment": "synthetic node",
        "Endpoint": [{"EndPointName": "direct", "HostName": "192.0.2.10", "Port": 22}],
        "Authentication": [
            {
                "AuthenticationName": "developer",
                "User": "developer",
                "IdentityFile": "keys/demo_ed25519",
            }
        ],
    }


def invoke(workspace, *args):
    return RUNNER.invoke(app, ["--workspace", str(workspace[0]), *args])


def select(config, names=None, **kwargs):
    return select_host(
        config, load_host_definition_map(config), server_name=SERVER, host_names=names, **kwargs
    )


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "dev",
        {},
        [1],
        [None],
        [""],
        ["dev", "DEV"],
        [SERVER],
        [SERVER.upper()],
        ["two names"],
        ["x\ny"],
        ["x\ty"],
        ["x\x00y"],
        ["*"],
        ["?"],
        ["!dev"],
        ["[ab]"],
        ["x#y"],
        ['x"y'],
        ["x'y"],
        ["a/b"],
        ["a\\b"],
        [".."],
        ["../dev"],
        ["-dev"],
        ["C:dev"],
        ["NUL"],
        ["dev."],
    ],
)
def test_alias_validation_is_strict(bad):
    with pytest.raises(ValueError):
        HostDefinition.from_dict({"ServerName": SERVER, "Aliases": bad})


@pytest.mark.parametrize("name", ["Demo_NODE-01.test", "_dev", "node-01", "node.test"])
def test_literal_names_preserve_spelling(name):
    host = HostDefinition.from_dict({"ServerName": name, "Aliases": ["Dev_01.test"]})
    assert host.to_dict()["ServerName"] == name
    assert host.aliases == ["Dev_01.test"]
    assert HostDefinition.from_dict({"ServerName": name}).aliases == []


@pytest.mark.parametrize("name", [None, 3, "", " foo", "foo ", "x\ny", "../x", "a/b", "a\\b", "*"])
def test_canonical_names_cannot_escape_key_paths(workspace, name):
    config = workspace[1]
    write_json(config.host_repo_path / "config.json", [{"ServerName": name}])
    before = snapshot(workspace[0])
    with pytest.raises(KeywharfError):
        render_selected_state(config)
    assert snapshot(workspace[0]) == before


@pytest.mark.parametrize(
    "other",
    [
        {"ServerName": SERVER},
        {"ServerName": SERVER.upper()},
        {"ServerName": "DEV"},
        {"ServerName": "other", "Aliases": [SERVER]},
        {"ServerName": "other", "Aliases": ["WORK"]},
    ],
)
def test_namespace_collisions_include_unselected_shells(workspace, other):
    config = workspace[1]
    write_json(config.host_repo_path / "config.json", [definition(), other])
    before = snapshot(workspace[0])
    assert not validate_workspace(config).ok
    for operation in (render_selected_state, apply_selected_state, load_host_definition_map):
        with pytest.raises(KeywharfError, match="Duplicate SSH name"):
            operation(config)
    assert snapshot(workspace[0]) == before


def test_selection_sets_defaults_order_and_preservation(workspace):
    config = workspace[1]
    select(config)
    assert load_state(config).get(SERVER).host_names == [SERVER]
    for names, expected in [
        (["dev"], ["dev"]),
        (["work", "dev", SERVER], [SERVER, "dev", "work"]),
        (["work"], ["work"]),
    ]:
        select(config, names)
        assert load_state(config).get(SERVER).host_names == expected
    first = select(config, ["work", SERVER, "dev"])[0].to_dict()
    second = select(config, ["dev", "work", SERVER])[0].to_dict()
    assert first == second
    select(config, ["dev"])
    payload = definition()
    payload["Aliases"].append("new-alias")
    payload["Endpoint"].append({"EndPointName": "alternate", "HostName": "192.0.2.11"})
    payload["Authentication"].append({"AuthenticationName": "alternate", "User": "tester"})
    write_json(
        config.host_repo_path / "config.json",
        [payload, {"ServerName": "draft", "Aliases": ["draft-alias"]}],
    )
    select(config, endpoint_name="alternate", authentication_name="alternate")
    entry = load_state(config).get(SERVER)
    assert entry.host_names == ["dev"]
    assert entry.endpoint_name == "alternate"
    assert entry.authentication_name == "alternate"
    assert render_selected_state(config).resolved_hosts[0].host_names == ["dev"]
    apply_selected_state(config)
    assert not validate_workspace(config).ok  # Unselected draft remains incomplete.


@pytest.mark.parametrize(
    "names", [[], ["missing"], ["DEV"], ["dev", "dev"], ["dev", "DEV"], ["a b"], [1]]
)
def test_failed_selection_is_atomic(workspace, names):
    config = workspace[1]
    select(config, ["work"])
    before = snapshot(workspace[0])
    with pytest.raises(KeywharfError):
        select(config, names)
    assert snapshot(workspace[0]) == before


def test_deleted_name_requires_explicit_replacement(workspace):
    config = workspace[1]
    select(config, ["dev"])
    result = update_host_definition(config, server_name=SERVER, aliases=["work"])
    assert result.warnings
    before = snapshot(workspace[0])
    failure = invoke(workspace, "select", SERVER)
    assert isinstance(failure.exception, KeywharfError)
    with pytest.raises(KeywharfError):
        apply_selected_state(config)
    assert snapshot(workspace[0]) == before
    assert invoke(workspace, "select", SERVER, "--name", "work").exit_code == 0
    assert load_state(config).get(SERVER).host_names == ["work"]


def test_explicit_name_selection_and_duplicate_rejection(workspace):
    config = workspace[1]
    assert invoke(workspace, "select", SERVER).exit_code == 0
    assert load_state(config).get(SERVER).host_names == [SERVER]
    result = invoke(workspace, "select", SERVER, "--name", "work")
    assert result.exit_code == 0
    assert load_state(config).get(SERVER).host_names == ["work"]
    before = snapshot(workspace[0])
    result = invoke(workspace, "select", SERVER, "--name", "dev", "--name", "dev")
    assert result.exit_code != 0
    assert snapshot(workspace[0]) == before


def test_alias_crud_preserves_other_fields_and_order(workspace):
    config = workspace[1]
    payload = definition()
    payload["ExtraConfig"] = [
        {"Key": "ServerAliveInterval", "Value": "30", "Comment": "keep alive"}
    ]
    write_json(config.host_repo_path / "config.json", [payload])
    for args in [
        ("repo", "host", "add", "draft", "--alias", "scratch", "--alias", "Draft_2.test"),
        ("repo", "host", "update", SERVER, "--comment", "changed"),
        ("repo", "host", "endpoint", "update", SERVER, "direct", "--comment", "endpoint note"),
        ("repo", "host", "auth", "update", SERVER, "developer", "--comment", "auth note"),
    ]:
        result = invoke(workspace, *args)
        assert result.exit_code == 0, result.exception
    entries = read_json(config.host_repo_path / "config.json")
    assert [entry["ServerName"] for entry in entries] == [SERVER, "draft"]
    assert entries[0]["Aliases"] == ["work", "dev"]
    assert entries[0]["ExtraConfig"] == payload["ExtraConfig"]
    assert entries[0]["Authentication"][0]["IdentityFile"] == "keys/demo_ed25519"
    assert "Endpoint" not in entries[1] and "Authentication" not in entries[1]
    assert entries[1]["Aliases"] == ["scratch", "Draft_2.test"]
    assert (
        invoke(workspace, "repo", "host", "update", "draft", "--alias", "replacement").exit_code
        == 0
    )
    before = snapshot(workspace[0])
    for args in [
        ("--alias", "DEV"),
        ("--alias", "x", "--clear-aliases"),
        ("--alias", "x", "--alias", "x"),
    ]:
        assert invoke(workspace, "repo", "host", "update", "draft", *args).exit_code != 0
        assert snapshot(workspace[0]) == before
    assert invoke(workspace, "repo", "host", "update", "draft", "--clear-aliases").exit_code == 0
    assert load_host_definition_map(config)["draft"].aliases == []
    assert not config.state_path.exists()
    assert not config.managed_config_path.exists()


def test_canonical_rename_does_not_resolve_old_reference_through_alias(workspace):
    config = workspace[1]
    select(config, ["dev"])
    before = config.state_path.read_bytes()
    result = update_host_definition(
        config, server_name=SERVER, new_name="renamed-node", aliases=[SERVER, "dev"]
    )
    assert result.warnings
    assert config.state_path.read_bytes() == before
    assert get_local_status(config, SERVER).status == "invalid"
    with pytest.raises(KeywharfError, match="not present"):
        render_selected_state(config)
    select_host(
        config, load_host_definition_map(config), server_name="renamed-node", host_names=[SERVER]
    )
    assert load_state(config).get(SERVER) is not None


def test_state_preserves_choices_and_read_only_bytes(workspace):
    config = workspace[1]
    other = definition()
    other.update(ServerName="other-node", Aliases=[])
    write_json(config.host_repo_path / "config.json", [definition(), other])
    payload = {
        "version": 2,
        "selected_hosts": [
            {
                "server_name": SERVER,
                "host_names": [SERVER],
                "endpoint_name": "direct",
                "authentication_name": "developer",
            },
            {
                "server_name": "other-node",
                "host_names": ["other-node"],
                "endpoint_name": None,
                "authentication_name": None,
            },
        ],
    }
    write_json(config.state_path, payload)
    before = snapshot(workspace[0])
    assert load_state(config).to_dict() == payload
    for args in [
        ("render", "--json"),
        ("validate", "--json"),
        ("show", "local", SERVER, "--json"),
        ("list", "repo", "--json"),
        ("apply", "--dry-run"),
    ]:
        result = invoke(workspace, *args)
        assert result.exit_code == 0, result.exception
    assert snapshot(workspace[0]) == before
    apply_selected_state(config)
    assert read_json(config.state_path) == payload  # Apply doesn't migrate state.
    assert not list(config.state_path.parent.glob("*.bak*"))
    assert invoke(workspace, "select", SERVER, "--name", "dev").exit_code == 0
    saved = read_json(config.state_path)
    assert saved["version"] == 2
    assert saved["selected_hosts"][0]["host_names"] == ["dev"]
    retained = saved["selected_hosts"][1]
    assert retained == payload["selected_hosts"][1]


@pytest.mark.parametrize(
    "payload",
    [
        {"version": 2, "selected_hosts": [{"server_name": SERVER}]},
        *[
            {"version": 2, "selected_hosts": [{"server_name": SERVER, "host_names": value}]}
            for value in [None, [], "dev", [1], ["dev", "dev"]]
        ],
        {"version": 1, "selected_hosts": [{"server_name": SERVER, "host_names": [SERVER]}]},
        {"version": 1, "selected_hosts": [{"server_name": SERVER}]},
        {"selected_hosts": [{"server_name": SERVER}]},
        {"selected_hosts": [{"server_name": SERVER, "host_names": [SERVER]}]},
        *[{"version": version, "selected_hosts": []} for version in [3, 99, None, "2", 2.0, True]],
    ],
)
def test_invalid_state_is_not_guessed_or_rewritten(workspace, payload):
    config = workspace[1]
    write_json(config.state_path, payload)
    before = snapshot(workspace[0])
    with pytest.raises(KeywharfError):
        load_state(config)
    assert invoke(workspace, "select", SERVER, "--name", "dev").exit_code != 0
    assert snapshot(workspace[0]) == before


def test_state_replace_failure_keeps_previous_bytes(workspace, monkeypatch):
    config = workspace[1]
    select(config, ["dev"])
    before = config.state_path.read_bytes()

    def fail(*args):
        raise OSError("replacement failed")

    monkeypatch.setattr("keywharf.storage.state_store.os.replace", fail)
    with pytest.raises(OSError):
        select(config, ["work"])
    assert config.state_path.read_bytes() == before
    assert not config.state_path.with_name("state.json.tmp").exists()


def test_managed_roundtrip_with_windows_paths():
    content = (
        "# This file is managed by keywharf\r\n# human\r\n"
        "# keywharf-owner: Demo_NODE.test\r\nHost Demo_NODE.test\r\n"
        "\tHostName 192.0.2.10\r\n\tIdentityFile C:\\ssh\\keys\\test\r\n"
    )
    host = parse_ssh_config(content)[0]
    assert host.server_name == "Demo_NODE.test"
    assert host.host_names == ["Demo_NODE.test"]
    assert host.authentication.identity_file == "C:/ssh/keys/test"
    host.host_names = ["work", "dev"]
    rendered = render_ssh_config([host])
    assert "# human\n# keywharf-owner: Demo_NODE.test\nHost dev work" in rendered
    assert parse_ssh_config(rendered)[0].to_dict() == host.to_dict()
    assert parse_ssh_config(rendered.replace("\n", "\r\n"))[0].to_dict() == host.to_dict()


@pytest.mark.parametrize(
    "content",
    [
        "#keywharf-owner: node\nHost dev\n",
        "# KEYWHARF-OWNER: node\nHost dev\n",
        "Host dev work\n",
        "Host dev\nHost DEV\n",
        "# keywharf-owner: node\n# keywharf-owner: node\nHost dev\n",
        "# keywharf-owner: node\nHost dev\n# keywharf-owner: NODE\nHost work\n",
        "# keywharf-owner: node\nHost dev\n# keywharf-owner: other\nHost dev\n",
        "# keywharf-owner: node\nHost dev\nHost node\n",
        "# keywharf-owner: ../node\nHost dev\n",
        "# keywharf-owner: node\n",
        "# keywharf-owner node\nHost dev\n",
        "Host dev\n# keywharf-owner: node\nUser test\n",
        "# keywharf-owner: node\nHost dev DEV\n",
    ],
)
def test_ambiguous_or_malformed_managed_ownership_is_rejected(content):
    with pytest.raises(ValueError):
        parse_ssh_config(content)


def test_managed_identity_disjoint_names_orphans_and_key_lifecycle(workspace):
    config = workspace[1]
    select(config, [SERVER, "dev"])
    plan = render_selected_state(config)
    assert len(plan.planned_key_copies) == 1
    apply_selected_state(config)
    key = config.managed_keys_dir / SERVER / "demo_ed25519"
    original = key.stat().st_mtime_ns
    for names in [["dev"], ["work"]]:
        select(config, names)
        status = get_local_status(config, SERVER)
        assert status.status == "pending"
        assert status.current_host.server_name == SERVER
        plan = render_selected_state(config)
        assert not plan.orphaned_hosts
        assert not plan.planned_key_copies and not plan.planned_key_deletes
        apply_selected_state(config)
        assert get_local_status(config, SERVER).status == "applied"
        assert key.stat().st_mtime_ns == original
        assert len(list(config.managed_keys_dir.rglob("demo_ed25519"))) == 1
    (config.host_repo_path / "config.json").unlink()
    assert get_local_status(config, SERVER).status == "invalid"
    write_json(config.host_repo_path / "config.json", [definition()])
    deselect_host(config, server_name=SERVER)
    assert [(s.server_name, s.status) for s in list_local_statuses(config)] == [
        (SERVER, "orphaned")
    ]
    with pytest.raises(KeywharfError, match="--allow-empty"):
        apply_selected_state(config)
    assert key.exists()
    apply_selected_state(config, allow_empty=True)
    assert not key.exists()
    assert not list_local_statuses(config)


def test_config_replacement_failure_cannot_delete_old_key(workspace, monkeypatch):
    config = workspace[1]
    select(config, ["dev"])
    apply_selected_state(config)
    before = config.managed_config_path.read_bytes()
    old_key = config.managed_keys_dir / SERVER / "demo_ed25519"
    payload = definition()
    payload["Authentication"][0]["IdentityFile"] = "keys/replacement"
    (config.host_repo_path / "keys/replacement").write_text("NEW SYNTHETIC KEY")
    write_json(config.host_repo_path / "config.json", [payload])

    def fail_replace(*args):
        assert (config.managed_keys_dir / SERVER / "replacement").exists()
        raise OSError("managed config replacement failed")

    monkeypatch.setattr("keywharf.storage.ssh_files.os.replace", fail_replace)
    with pytest.raises(OSError):
        apply_selected_state(config)
    assert old_key.exists()
    assert config.managed_config_path.read_bytes() == before


def test_direct_models_and_services_cannot_bypass_name_validation(workspace):
    host = HostDefinition.from_dict(definition())
    host.aliases = ["dev", "DEV"]
    selection = SelectedHostState(SERVER, ["dev"])
    with pytest.raises(KeywharfError):
        resolve_selection({SERVER: host}, selection)
    with pytest.raises(ValueError):
        render_ssh_config([SSHHostConfig(SERVER, ["*"])])
    state = LocalState(selected_hosts=[selection, selection])
    with pytest.raises(KeywharfError, match="duplicate"):
        save_state(workspace[1], state)
    assert not workspace[1].state_path.exists()


def test_cli_complete_disposable_flow_and_views(workspace):
    config = workspace[1]
    write_json(config.host_repo_path / "config.json", [])
    for args in [
        ("repo", "host", "add", SERVER, "--alias", "dev", "--alias", "work"),
        (
            "repo",
            "host",
            "endpoint",
            "add",
            SERVER,
            "direct",
            "--hostname",
            "192.0.2.10",
            "--port",
            "22",
        ),
        (
            "repo",
            "host",
            "auth",
            "add",
            SERVER,
            "developer",
            "--user",
            "developer",
            "--identity-file",
            "keys/demo_ed25519",
        ),
        ("select", SERVER, "--name", "dev", "--name", SERVER),
        ("render", "--json"),
        ("apply",),
    ]:
        result = invoke(workspace, *args)
        assert result.exit_code == 0, (args, result.exception, result.output)
    for names in [["dev"], ["work"]]:
        assert invoke(workspace, "select", SERVER, "--name", names[0]).exit_code == 0
        assert invoke(workspace, "apply").exit_code == 0
        (result,) = json.loads(invoke(workspace, "show", "local", SERVER, "--json").output)[
            "blocks"
        ]
        assert result["status"] == "applied"
        assert result["current_host"]["server_name"] == SERVER
        assert result["current_host"]["host_names"] == names
        assert "name" not in result["current_host"]
    assert invoke(workspace, "deselect", SERVER).exit_code == 0
    assert invoke(workspace, "apply", "--allow-empty").exit_code == 0
    assert not config.main_config_path.exists()


def test_openssh_resolves_both_names_without_network(workspace):
    ssh = shutil.which("ssh")
    if ssh is None:
        pytest.skip("OpenSSH ssh executable unavailable")
    config = workspace[1]
    select(config, ["dev", SERVER])
    apply_selected_state(config)
    effective = []
    for name in [SERVER, "dev"]:
        result = subprocess.run(
            [ssh, "-G", "-F", str(config.managed_config_path), name],
            capture_output=True,
            text=True,
            check=True,
        )
        fields = dict(line.split(None, 1) for line in result.stdout.splitlines() if " " in line)
        effective.append({key: fields[key] for key in ["hostname", "port", "user", "identityfile"]})
    assert (
        effective[0]
        == effective[1]
        == {
            "hostname": "192.0.2.10",
            "port": "22",
            "user": "developer",
            "identityfile": (config.managed_keys_dir / SERVER / "demo_ed25519").as_posix(),
        }
    )


@pytest.mark.parametrize(
    "args, module, owner",
    [
        (("select", SERVER, "--name", "dev", "--name", SERVER), "keywharf.commands.select", SERVER),
        (
            ("repo", "host", "add", "draft", "--alias", "scratch", "--alias", "work-2"),
            "keywharf.commands.repo.helpers",
            "draft",
        ),
        (
            ("repo", "host", "update", SERVER, "--alias", "scratch", "--alias", "work-2"),
            "keywharf.commands.repo.helpers",
            SERVER,
        ),
    ],
)
def test_repeated_options_survive_privilege_retry(workspace, monkeypatch, args, module, owner):
    captured = []

    def fake_reexec(**kwargs):
        assert kwargs["sudo_requested"]
        if captured:
            return False
        captured.extend(kwargs["invocation"].with_sudo_flag().argv)
        return True

    monkeypatch.setattr(f"{module}.maybe_reexec_with_sudo", fake_reexec)
    before = snapshot(workspace[0])
    result = invoke(workspace, *args, "--sudo")
    assert result.exit_code == 0, result.exception
    assert snapshot(workspace[0]) == before
    retry = RUNNER.invoke(app, captured)
    assert retry.exit_code == 0, retry.exception
    if args[0] == "select":
        assert load_state(workspace[1]).get(owner).host_names == [SERVER, "dev"]
    else:
        assert load_host_definition_map(workspace[1])[owner].aliases == ["scratch", "work-2"]


def test_missing_state_read_only_commands_do_not_create_it(workspace):
    before = snapshot(workspace[0])
    for args in [("render", "--json"), ("local", "list", "--json"), ("validate", "--json")]:
        assert invoke(workspace, *args).exit_code == 0
    assert snapshot(workspace[0]) == before


def test_deselect_preserves_unrelated_entries(workspace):
    config = workspace[1]
    write_json(
        config.state_path,
        {
            "version": 2,
            "selected_hosts": [
                {
                    "server_name": SERVER,
                    "host_names": [SERVER],
                    "endpoint_name": "direct",
                    "authentication_name": "developer",
                },
                {
                    "server_name": "other-node",
                    "host_names": ["other-node"],
                    "endpoint_name": None,
                    "authentication_name": None,
                },
            ],
        },
    )
    assert invoke(workspace, "deselect", SERVER).exit_code == 0
    assert read_json(config.state_path) == {
        "version": 2,
        "selected_hosts": [
            {
                "server_name": "other-node",
                "host_names": ["other-node"],
                "endpoint_name": None,
                "authentication_name": None,
            },
        ],
    }


def test_endpoint_and_auth_add_remove_preserve_aliases(workspace):
    for args in [
        ("repo", "host", "endpoint", "add", SERVER, "alternate", "--hostname", "192.0.2.11"),
        ("repo", "host", "auth", "add", SERVER, "alternate", "--user", "tester"),
        ("repo", "host", "endpoint", "remove", SERVER, "alternate"),
        ("repo", "host", "auth", "remove", SERVER, "alternate"),
    ]:
        result = invoke(workspace, *args)
        assert result.exit_code == 0, result.exception
        assert read_json(workspace[1].host_repo_path / "config.json")[0]["Aliases"] == [
            "work",
            "dev",
        ]


def test_alias_add_collision_and_removed_host_warning_without_state_changes(workspace):
    config = workspace[1]
    before = snapshot(workspace[0])
    for args in [
        ("repo", "host", "add", "DEV"),
        ("repo", "host", "add", "another", "--alias", "WORK"),
    ]:
        assert invoke(workspace, *args).exit_code != 0
        assert snapshot(workspace[0]) == before
    select(config, ["dev"])
    state = config.state_path.read_bytes()
    result = invoke(workspace, "repo", "host", "remove", SERVER, "--json")
    assert result.exit_code == 0, result.exception
    assert json.loads(result.output)["warnings"]
    assert config.state_path.read_bytes() == state
    assert get_local_status(config, SERVER).status == "invalid"


def test_ambiguous_existing_managed_config_blocks_apply_before_any_writes(workspace):
    config = workspace[1]
    select(config, ["dev"])
    config.managed_config_path.parent.mkdir(parents=True)
    config.managed_config_path.write_text("# keywharf-owner: demo-node-01\nHost dev\nHost dev\n")
    before = snapshot(workspace[0])
    with pytest.raises(KeywharfError, match="Invalid managed config"):
        apply_selected_state(config)
    assert snapshot(workspace[0]) == before
    assert not validate_workspace(config).ok


def test_reserved_ownership_comment_cannot_be_forged_by_human_comment(workspace):
    config = workspace[1]
    select(config, ["dev"])
    payload = definition()
    payload["Comment"] = "keywharf-owner: other-node"
    write_json(config.host_repo_path / "config.json", [payload])
    before = snapshot(workspace[0])
    with pytest.raises(KeywharfError, match="reserved"):
        apply_selected_state(config)
    assert snapshot(workspace[0]) == before


@pytest.mark.parametrize("query", ["DEV", "node-01", "192.0.2.10"])
def test_select_queries_converge_on_same_canonical_state_and_render(workspace, query):
    config = workspace[1]
    assert invoke(workspace, "select", SERVER, "--name", SERVER, "--name", "dev").exit_code == 0
    before = load_state(config)
    result = invoke(workspace, "select", query, "--name", "dev", "--name", SERVER)
    assert result.exit_code == 0, result.exception
    assert load_state(config) == before
    plan = render_selected_state(config)
    assert len(plan.resolved_hosts) == len(plan.planned_key_copies) == 1
    assert plan.resolved_hosts[0].server_name == SERVER
    assert plan.resolved_hosts[0].host_names == [SERVER, "dev"]
    assert plan.planned_key_copies[0].target.parent.name == SERVER
    assert not config.managed_config_path.exists()


def test_dash_prefixed_query_survives_sudo_retry(workspace, monkeypatch):
    captured = []

    def reexec(**kwargs):
        assert kwargs["sudo_requested"]
        if captured:
            return False
        captured.extend(kwargs["invocation"].with_sudo_flag().argv)
        return True

    monkeypatch.setattr("keywharf.commands.select.maybe_reexec_with_sudo", reexec)
    result = invoke(workspace, "select", "--sudo", "--", "-node")
    assert result.exit_code == 0, result.exception
    assert not workspace[1].state_path.exists()
    result = RUNNER.invoke(app, captured)
    assert result.exit_code == 0, result.exception
    selection = load_state(workspace[1]).get(SERVER)
    assert selection.host_names == [SERVER]


def test_alias_lookup_does_not_enable_names_and_reselection_preserves_them(workspace):
    config = workspace[1]
    assert invoke(workspace, "select", "dev").exit_code == 0
    assert load_state(config).get(SERVER).host_names == [SERVER]
    assert invoke(workspace, "select", "work", "--name", "dev").exit_code == 0
    assert invoke(workspace, "select", "192.0.2.10").exit_code == 0
    assert load_state(config).get(SERVER).host_names == ["dev"]
    assert len(load_state(config).selected_hosts) == 1


def add_search_peer(config):
    peer = definition()
    peer.update(ServerName="demo-node-02", Aliases=[])
    write_json(config.host_repo_path / "config.json", [peer, definition()])


def test_partial_host_query_keeps_prefix_and_substring_candidates(workspace):
    config = workspace[1]
    peer = definition()
    peer.update(ServerName="node-02", Aliases=[])
    write_json(config.host_repo_path / "config.json", [peer, definition()])
    definitions = load_host_definition_map(config)
    assert find_host_candidates(definitions, "node") == [SERVER, "node-02"]
    before = snapshot(workspace[0])
    result = invoke(workspace, "select", "node")
    assert isinstance(result.exception, KeywharfError)
    assert snapshot(workspace[0]) == before


@pytest.mark.parametrize("query", ["missing", "demo-node", "192.0.2.10"])
def test_failed_or_ambiguous_query_leaves_workspace_unchanged(workspace, query):
    config = workspace[1]
    select(config, ["dev"])
    add_search_peer(config)
    before = snapshot(workspace[0])
    result = invoke(workspace, "select", query)
    assert isinstance(result.exception, KeywharfError)
    assert snapshot(workspace[0]) == before


def test_hostname_lookup_does_not_choose_matching_endpoint(workspace):
    config = workspace[1]
    payload = definition()
    payload["Endpoint"].append({"EndPointName": "alternate", "HostName": "192.0.2.11"})
    write_json(config.host_repo_path / "config.json", [payload])
    before = snapshot(workspace[0])
    failure = invoke(workspace, "select", "192.0.2.11")
    assert isinstance(failure.exception, KeywharfError)
    assert snapshot(workspace[0]) == before
    result = invoke(workspace, "select", "192.0.2.11", "--endpoint", "direct")
    assert result.exit_code == 0, result.exception
    assert load_state(config).get(SERVER).endpoint_name == "direct"
