"""Services for manager-owned SSH config host blocks."""

from __future__ import annotations

from pathlib import Path

from keywharf.config.resolver import ResolvedManagerConfig
from keywharf.domain.errors import KeywharfError
from keywharf.domain.models import SSHHostConfig
from keywharf.services.managed_config_applier import apply_managed_config
from keywharf.services.managed_config_renderer import render_managed_config
from keywharf.ssh_config.parser import parse_ssh_config
from keywharf.storage.managed_files import read_managed_config


def load_managed_hosts(config: ResolvedManagerConfig) -> list[SSHHostConfig]:
    content = read_managed_config(config)
    if not content.strip():
        return []
    try:
        return sorted(
            parse_ssh_config(content), key=lambda host: (host.server_name, host.host_names)
        )
    except ValueError as exc:
        raise KeywharfError(f"Invalid managed config: {exc}") from exc


def identity_sources_by_target(hosts: list[SSHHostConfig]) -> dict[Path, Path]:
    """Each managed identity has exactly one source, even when used in many blocks."""
    sources: dict[Path, Path] = {}
    for host in hosts:
        source = host.get_ssh_original_identity_file()
        target = host.get_ssh_identity_file()
        if source and target:
            src = Path(source).expanduser().resolve()
            dst = Path(target).expanduser().resolve()
            if sources.setdefault(dst, src) != src:
                raise KeywharfError(
                    f"Different identity files target '{dst}'. "
                    "Use distinct file names for this server."
                )
    return sources


def render_managed_hosts(hosts: list[SSHHostConfig]) -> str:
    return render_managed_config(hosts)


def write_managed_hosts(
    config: ResolvedManagerConfig,
    hosts: list[SSHHostConfig],
    *,
    backup: bool = True,
) -> None:
    apply_managed_config(config, render_managed_hosts(hosts), backup=backup)
