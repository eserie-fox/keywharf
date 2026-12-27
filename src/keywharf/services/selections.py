"""State mutation services for selected hosts from the host repo."""

from __future__ import annotations

from keywharf.config.resolver import ResolvedManagerConfig
from keywharf.domain.errors import KeywharfError
from keywharf.domain.models import (
    HostDefinition,
    LocalState,
    SelectedHostState,
)
from keywharf.services.host_definitions import (
    build_host_config_from_selection,
    resolve_selection,
    validate_host_repo_structure,
)
from keywharf.services.managed_hosts import identity_sources_by_target
from keywharf.services.privilege import can_read_path, can_write_file, root_owned_hint
from keywharf.storage.host_repo import host_repo_config_path
from keywharf.storage.state_store import load_state, save_state


def load_selected_state(config: ResolvedManagerConfig) -> LocalState:
    return load_state(config)


def replace_host_selections(
    config: ResolvedManagerConfig,
    host_definitions: dict[str, HostDefinition],
    *,
    server_name: str,
    selections: list[SelectedHostState],
    previous: list[SelectedHostState],
) -> None:
    """Replace one server's entire selection after validating every intended block."""
    if server_name not in host_definitions:
        raise KeywharfError(f"Unknown canonical ServerName: {server_name}")
    validation = validate_host_repo_structure(config, list(host_definitions.values()))
    if validation.errors:
        raise KeywharfError("\n".join(validation.errors))

    if any(selection.server_name != server_name for selection in selections):
        raise KeywharfError("All selections must belong to the chosen server.")
    hosts = []
    for item in selections:
        _, host = build_host_config_from_selection(config, host_definitions, item)
        hosts.append(host)
    identity_sources_by_target(hosts)

    state = load_state(config)
    if state.for_server(server_name) != previous:
        raise KeywharfError(f"Selections for '{server_name}' changed. Run select again.")
    state.remove(server_name)
    state.selected_hosts.extend(selections)
    save_state(config, state)


def select_host(
    config: ResolvedManagerConfig,
    host_definitions: dict[str, HostDefinition],
    *,
    server_name: str,
    endpoint_name: str | None = None,
    authentication_name: str | None = None,
    host_names: list[str] | None = None,
    add: bool = False,
) -> tuple[LocalState, SelectedHostState]:
    validation = validate_host_repo_structure(config, list(host_definitions.values()))
    if validation.errors:
        raise KeywharfError("\n".join(validation.errors))
    state = load_state(config)
    if host_names is None:
        if add:
            raise KeywharfError("--add requires at least one explicit --name.")
        existing = state.for_server(server_name)
        if len(existing) > 1:
            raise KeywharfError(
                f"Multiple selections for '{server_name}'. Specify the complete --name set "
                "of one group, or use --add with a new name."
            )
        host_names = existing[0].host_names if existing else [server_name]
    try:
        selection = SelectedHostState(
            server_name=server_name,
            host_names=host_names,
            endpoint_name=endpoint_name,
            authentication_name=authentication_name,
        )
    except ValueError as exc:
        raise KeywharfError(str(exc)) from exc
    resolve_selection(host_definitions, selection)

    try:
        state.upsert(selection, add=add)
    except ValueError as exc:
        raise KeywharfError(str(exc)) from exc
    save_state(config, state)
    return state, selection


def deselect_host(
    config: ResolvedManagerConfig,
    *,
    server_name: str,
    name: str | None = None,
) -> tuple[LocalState, list[SelectedHostState]]:
    state = load_state(config)
    removed = state.remove(server_name, name=name)
    if not removed:
        if name is not None:
            raise KeywharfError(f"SSH name '{name}' is not enabled for '{server_name}'.")
        raise KeywharfError(f"Host '{server_name}' is not selected in local state.")
    save_state(config, state)
    return state, removed


def analyze_select_root_requirements(config: ResolvedManagerConfig) -> list[str]:
    """Return privilege reasons for mutating local state from host-repo data."""

    reasons: list[str] = []
    host_repo_config = host_repo_config_path(config)
    if host_repo_config.exists() and not can_read_path(host_repo_config):
        hint = root_owned_hint(host_repo_config)
        reasons.append(
            f"host repo config is not readable by current user: {host_repo_config}{hint}"
        )
    if config.state_path.exists() and not can_read_path(config.state_path):
        hint = root_owned_hint(config.state_path)
        reasons.append(f"state file is not readable by current user: {config.state_path}{hint}")
    if not can_write_file(config.state_path):
        hint = root_owned_hint(config.state_path.parent)
        reasons.append(
            f"state file path is not writable by current user: {config.state_path}{hint}"
        )
    return reasons


def analyze_deselect_root_requirements(config: ResolvedManagerConfig) -> list[str]:
    """Return privilege reasons for mutating local state only."""

    reasons: list[str] = []
    if config.state_path.exists() and not can_read_path(config.state_path):
        hint = root_owned_hint(config.state_path)
        reasons.append(f"state file is not readable by current user: {config.state_path}{hint}")
    if not can_write_file(config.state_path):
        hint = root_owned_hint(config.state_path.parent)
        reasons.append(
            f"state file path is not writable by current user: {config.state_path}{hint}"
        )
    return reasons
