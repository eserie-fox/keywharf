"""Resolve local state into a desired managed-config preview."""

from __future__ import annotations

import filecmp

from keywharf.config.resolver import ResolvedManagerConfig
from keywharf.domain.errors import KeywharfError
from keywharf.domain.results import ManagedKeyCopyPlan, RenderResult
from keywharf.services.host_definitions import (
    build_host_config_from_selection,
    load_host_definition_list,
    load_host_definition_map,
    validate_host_repo_structure,
    validate_selection,
)
from keywharf.services.host_repo_setup import missing_host_repo_config_message
from keywharf.services.managed_config_renderer import render_managed_config
from keywharf.services.managed_hosts import identity_sources_by_target, load_managed_hosts
from keywharf.services.validate import collect_workspace_warnings
from keywharf.storage.ssh_files import list_managed_key_files
from keywharf.storage.state_store import load_state


def render_selected_state(config: ResolvedManagerConfig) -> RenderResult:
    try:
        host_definition_list = load_host_definition_list(config)
    except FileNotFoundError as exc:
        raise KeywharfError(missing_host_repo_config_message(config), exit_code=2) from exc

    structure_validation = validate_host_repo_structure(config, host_definition_list)
    if not structure_validation.ok:
        raise KeywharfError("\n".join(structure_validation.errors))

    state = load_state(config)
    host_definitions = load_host_definition_map(config)
    current_hosts = load_managed_hosts(config)

    selection_errors: list[str] = []
    for selection in state.selected_hosts:
        selection_errors.extend(validate_selection(host_definitions, selection))
    if selection_errors:
        raise KeywharfError("\n".join(selection_errors))

    resolved_selections = []
    desired_hosts = []

    for selection in state.selected_hosts:
        resolved, host = build_host_config_from_selection(
            config,
            host_definitions,
            selection,
        )
        resolved_selections.append(resolved)
        desired_hosts.append(host)

    desired_key_targets = identity_sources_by_target(desired_hosts)
    planned_key_copies = [
        ManagedKeyCopyPlan(source=source, target=target)
        for target, source in desired_key_targets.items()
        if not target.exists() or not filecmp.cmp(source, target, shallow=False)
    ]

    existing_key_targets = {
        config.managed_keys_dir / relative_path
        for relative_path in list_managed_key_files(config.managed_keys_dir)
    }
    planned_key_deletes = sorted(
        existing_key_targets - desired_key_targets.keys(),
        key=lambda item: item.as_posix(),
    )

    content = render_managed_config(desired_hosts)
    state_names = {item.server_name for item in state.selected_hosts}
    orphaned_hosts = sorted({host.server_name for host in current_hosts} - state_names)

    return RenderResult(
        content=content,
        resolved_hosts=desired_hosts,
        resolved_selections=resolved_selections,
        planned_key_copies=planned_key_copies,
        planned_key_deletes=planned_key_deletes,
        warnings=collect_workspace_warnings(config, state=state, current_hosts=current_hosts),
        orphaned_hosts=orphaned_hosts,
        in_sync=_managed_output_matches(current_hosts, desired_hosts)
        and not planned_key_copies
        and not planned_key_deletes,
    )


def _managed_output_matches(current_hosts, desired_hosts) -> bool:
    if len(current_hosts) != len(desired_hosts):
        return False
    return [host.to_dict() for host in current_hosts] == [host.to_dict() for host in desired_hosts]
