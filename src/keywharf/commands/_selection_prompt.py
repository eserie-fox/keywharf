"""CLI helpers for completing select command choices."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Literal, TypeVar

import typer

from keywharf.domain.errors import KeywharfError
from keywharf.domain.models import (
    HostAuthenticationOption,
    HostDefinition,
    HostEndpointOption,
    SelectedHostState,
)
from keywharf.services.host_definitions import resolve_host_names
from keywharf.services.host_search import find_host_candidates

OptionT = TypeVar("OptionT", HostEndpointOption, HostAuthenticationOption)


def complete_host_selector(host_definitions: dict[str, HostDefinition], *, query: str) -> str:
    candidates = find_host_candidates(host_definitions, query)
    if not candidates:
        raise KeywharfError(f"No hosts match query: {query!r}.")
    if len(candidates) == 1:
        return candidates[0]
    if not supports_interactive_selection():
        raise KeywharfError(
            f"Host query {query!r} matches multiple hosts and interactive selection "
            "is unavailable. Pass a canonical ServerName or a more specific query. "
            f"Candidates: {', '.join(candidates)}."
        )

    typer.echo(f"Select host matching {query!r}:")
    for index, server_name in enumerate(candidates, start=1):
        host = host_definitions[server_name]
        aliases = ", ".join(host.aliases) or "-"
        hostnames = (
            ", ".join(dict.fromkeys(e.hostname for e in host.endpoints if e.hostname)) or "-"
        )
        typer.echo(f"{index}. {server_name} | aliases={aliases} | hostnames={hostnames}")
    return candidates[_prompt_choice("host", len(candidates)) - 1]


def prompt_selections(
    host_definitions: dict[str, HostDefinition],
    *,
    server_name: str,
    endpoint_name: str | None,
    authentication_name: str | None,
) -> list[SelectedHostState]:
    """Collect complete groups without making any changes while prompting."""
    host = host_definitions[server_name]
    available = dict(enumerate([server_name, *host.aliases], start=1))
    groups: list[SelectedHostState] = []
    while available:
        names = _choose_group(host, available) if host.aliases else [server_name]
        if not names:
            break
        endpoint, auth = complete_selection_names(
            host_definitions,
            server_name=server_name,
            endpoint_name=endpoint_name,
            authentication_name=authentication_name,
        )
        groups.append(SelectedHostState(server_name, names, endpoint, auth))
        available = {index: name for index, name in available.items() if name not in names}
    return groups


def _choose_group(host: HostDefinition, available: dict[int, str]) -> list[str]:
    typer.echo("Choose names for one connection. You can add another group before saving.")
    for index, name in available.items():
        typer.echo(f"{index}. {name}")
    while True:
        answer = typer.prompt(
            "Numbers separated by commas (Enter to finish)", default="", show_default=False
        )
        if not answer.strip():
            return []
        try:
            indices = [int(part.strip()) for part in answer.split(",")]
            if any(index not in available for index in indices):
                raise ValueError("Choose only available SSH names.")
            return resolve_host_names(host, [available[index] for index in indices])
        except (ValueError, KeywharfError) as exc:
            typer.echo(f"Error: {exc}", err=True)


def complete_selection_names(
    host_definitions: dict[str, HostDefinition],
    *,
    server_name: str,
    endpoint_name: str | None,
    authentication_name: str | None,
) -> tuple[str | None, str | None]:
    host_definition = host_definitions.get(server_name)
    if host_definition is None:
        return endpoint_name, authentication_name

    resolved_endpoint = _complete_option_name(
        host_definition.endpoints,
        requested_name=endpoint_name,
        server_name=server_name,
        label="endpoint",
        flag_name="--endpoint",
        formatter=_format_endpoint_choice,
    )
    resolved_auth = _complete_option_name(
        host_definition.authentication,
        requested_name=authentication_name,
        server_name=server_name,
        label="authentication",
        flag_name="--auth",
        formatter=_format_auth_choice,
    )
    return resolved_endpoint, resolved_auth


def _complete_option_name(
    options: Sequence[OptionT],
    *,
    requested_name: str | None,
    server_name: str,
    label: str,
    flag_name: str,
    formatter: Callable[[OptionT], str],
) -> str | None:
    if requested_name is not None or not options:
        return requested_name

    if len(options) == 1:
        return options[0].name

    available_names = [option.name for option in options if option.name is not None]
    if len(available_names) != len(options):
        return requested_name

    if not supports_interactive_selection():
        available = ", ".join(available_names)
        raise KeywharfError(
            f"Config '{server_name}' has multiple {label} options and interactive "
            "selection is unavailable. "
            f"Pass {flag_name} <stable_name>. Available {label} stable names: {available}."
        )

    typer.echo(f"Select {label} for '{server_name}':")
    for index, option in enumerate(options, start=1):
        typer.echo(f"{index}. {formatter(option)}")
    choice = _prompt_choice(label, len(options))
    return options[choice - 1].name


def _prompt_choice(label: str, option_count: int) -> int:
    while True:
        raw_choice = typer.prompt(f"Enter {label} number", show_choices=False)
        try:
            choice = int(raw_choice)
        except ValueError:
            typer.echo(f"Error: '{raw_choice}' is not a valid integer range.", err=True)
            continue
        if 1 <= choice <= option_count:
            return choice
        typer.echo(f"Error: {choice} is not in the range 1<=x<={option_count}.", err=True)


def supports_interactive_selection() -> bool:
    return _stream_is_tty("stdin") and _stream_is_tty("stdout")


def _stream_is_tty(name: Literal["stdin", "stdout", "stderr"]) -> bool:
    stream = typer.get_text_stream(name)
    isatty = getattr(stream, "isatty", None)
    if isatty is None:
        return False
    try:
        return bool(isatty())
    except OSError:
        return False


def _format_endpoint_choice(
    option: HostEndpointOption | HostAuthenticationOption,
) -> str:
    endpoint = _require_endpoint(option)
    parts = [endpoint.name or "-", _format_endpoint_target(endpoint)]
    if endpoint.comment:
        parts.append(endpoint.comment)
    return " | ".join(parts)


def _format_endpoint_target(endpoint: HostEndpointOption) -> str:
    if endpoint.hostname and endpoint.port is not None:
        return f"{endpoint.hostname}:{endpoint.port}"
    if endpoint.hostname:
        return endpoint.hostname
    if endpoint.port is not None:
        return f"port={endpoint.port}"
    return "-"


def _format_auth_choice(option: HostEndpointOption | HostAuthenticationOption) -> str:
    auth = _require_auth(option)
    parts = [
        auth.name or "-",
        f"user={auth.user or '-'}",
        f"identity={auth.identity_file or '-'}",
    ]
    if auth.comment:
        parts.append(auth.comment)
    return " | ".join(parts)


def _require_endpoint(
    option: HostEndpointOption | HostAuthenticationOption,
) -> HostEndpointOption:
    if isinstance(option, HostEndpointOption):
        return option
    raise TypeError(f"Expected HostEndpointOption, got {type(option)!r}")


def _require_auth(
    option: HostEndpointOption | HostAuthenticationOption,
) -> HostAuthenticationOption:
    if isinstance(option, HostAuthenticationOption):
        return option
    raise TypeError(f"Expected HostAuthenticationOption, got {type(option)!r}")
