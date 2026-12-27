"""Read-only local status views derived from state and managed output."""

from __future__ import annotations

from collections import defaultdict

from keywharf.config.resolver import ResolvedManagerConfig
from keywharf.domain.errors import KeywharfError
from keywharf.domain.results import LocalHostStatus
from keywharf.services.host_definitions import (
    build_host_config_from_selection,
    load_host_definition_map,
)
from keywharf.services.managed_hosts import load_managed_hosts
from keywharf.storage.state_store import load_state


def list_local_statuses(config: ResolvedManagerConfig) -> list[LocalHostStatus]:
    state = load_state(config)
    current_hosts = load_managed_hosts(config)
    # Match exact name sets before pairing a renamed single block with its old output.
    current = {(h.server_name, tuple(h.host_names)): h for h in current_hosts}
    desired = {(s.server_name, tuple(s.host_names)) for s in state.selected_hosts}
    matches = {key: current.pop(key) for key in desired if key in current}
    pending: dict[str, list[tuple[str, ...]]] = defaultdict(list)
    stale: dict[str, list[tuple[str, ...]]] = defaultdict(list)
    for owner, names in desired - matches.keys():
        pending[owner].append(names)
    for owner, names in current:
        stale[owner].append(names)
    for owner in pending.keys() & stale.keys():
        if len(pending[owner]) == len(stale[owner]) == 1:
            matches[owner, pending[owner][0]] = current.pop((owner, stale[owner][0]))

    host_definitions = None
    host_repo_error = None
    try:
        host_definitions = load_host_definition_map(config)
    except Exception as exc:
        host_repo_error = str(exc)

    statuses: list[LocalHostStatus] = []
    for selection in state.selected_hosts:
        current_host = matches.get((selection.server_name, tuple(selection.host_names)))
        if host_definitions is None:
            statuses.append(
                LocalHostStatus(
                    server_name=selection.server_name,
                    status="invalid",
                    selection=selection,
                    current_host=current_host,
                    reason=host_repo_error,
                )
            )
            continue

        try:
            resolved, desired_host = build_host_config_from_selection(
                config,
                host_definitions,
                selection,
            )
        except Exception as exc:
            statuses.append(
                LocalHostStatus(
                    server_name=selection.server_name,
                    status="invalid",
                    selection=selection,
                    current_host=current_host,
                    reason=str(exc),
                )
            )
            continue

        status = "pending"
        if current_host is not None and current_host.to_dict() == desired_host.to_dict():
            status = "applied"
        statuses.append(
            LocalHostStatus(
                server_name=selection.server_name,
                status=status,
                selection=selection,
                desired_host=desired_host,
                current_host=current_host,
                resolved_selection=resolved,
            )
        )

    for (name, _), current_host in sorted(current.items()):
        statuses.append(
            LocalHostStatus(
                server_name=name,
                status="orphaned",
                current_host=current_host,
                reason="Managed config contains this block, but local state does not.",
            )
        )

    statuses.sort(key=lambda item: (item.server_name, item.status))
    return statuses


def get_local_statuses(config: ResolvedManagerConfig, server_name: str) -> list[LocalHostStatus]:
    items = [s for s in list_local_statuses(config) if s.server_name == server_name]
    if not items:
        raise KeywharfError(f"No local host named '{server_name}' in state or managed config.")
    return items


def get_local_status(config: ResolvedManagerConfig, server_name: str) -> LocalHostStatus:
    items = get_local_statuses(config, server_name)
    if len(items) != 1:
        raise KeywharfError(f"Multiple blocks for '{server_name}'. Use get_local_statuses.")
    return items[0]
