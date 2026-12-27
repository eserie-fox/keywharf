"""Select command."""

from __future__ import annotations

import typer

from keywharf.commands._invocation import build_command_invocation
from keywharf.commands._privilege import (
    maybe_reexec_with_sudo,
    raise_for_missing_privileges,
)
from keywharf.commands._selection_prompt import (
    complete_host_selector,
    complete_selection_names,
    prompt_selections,
    supports_interactive_selection,
)
from keywharf.commands.context import get_host_definitions, get_manager_config
from keywharf.services.selections import (
    analyze_select_root_requirements,
    load_selected_state,
    replace_host_selections,
    select_host,
)


def register(app: typer.Typer) -> None:
    @app.command("select")
    def select_command(
        ctx: typer.Context,
        server_name: str = typer.Argument(
            ..., help="Host query: ServerName, alias, or endpoint hostname (exact or partial)."
        ),
        endpoint: str | None = typer.Option(
            None,
            "--endpoint",
            help=(
                "Stable EndPointName to select. Omit to auto-select a singleton endpoint "
                "or prompt in an interactive terminal."
            ),
        ),
        auth: str | None = typer.Option(
            None,
            "--auth",
            help=(
                "Stable AuthenticationName to select. Omit to auto-select a singleton "
                "authentication or prompt in an interactive terminal."
            ),
        ),
        names: list[str] | None = typer.Option(
            None,
            "--name",
            help="Enable a literal SSH name. Repeat for every name in the selection.",
        ),
        add: bool = typer.Option(
            False, "--add", help="Add a separate selection with new --name values."
        ),
        sudo: bool = typer.Option(
            False,
            "--sudo",
            help="Re-exec the full command via sudo when root is required.",
        ),
    ) -> None:
        """Choose SSH names and connections for one server."""

        invocation = build_command_invocation(ctx)
        if maybe_reexec_with_sudo(
            operation="select",
            sudo_requested=sudo,
            invocation=invocation,
            subject="the state file",
        ):
            return

        config = get_manager_config(ctx)
        raise_for_missing_privileges(
            operation="select",
            reasons=analyze_select_root_requirements(config),
            invocation=invocation,
            subject="the state file",
        )
        host_definitions = get_host_definitions(ctx)
        server_name = complete_host_selector(host_definitions, query=server_name)
        if not names and not add and supports_interactive_selection():
            previous = load_selected_state(config).for_server(server_name)
            selections = prompt_selections(
                host_definitions,
                server_name=server_name,
                endpoint_name=endpoint,
                authentication_name=auth,
            )
            removed = {name for item in previous for name in item.host_names} - {
                name for item in selections for name in item.host_names
            }
            if removed:
                typer.confirm(
                    f"Remove {', '.join(sorted(removed))} from '{server_name}'?",
                    default=False,
                    abort=True,
                )
            elif not selections:
                return
            replace_host_selections(
                config,
                host_definitions,
                server_name=server_name,
                selections=selections,
                previous=previous,
            )
        else:
            endpoint_name, authentication_name = complete_selection_names(
                host_definitions,
                server_name=server_name,
                endpoint_name=endpoint,
                authentication_name=auth,
            )
            select_host(
                config,
                host_definitions,
                server_name=server_name,
                endpoint_name=endpoint_name,
                authentication_name=authentication_name,
                host_names=names or None,
                add=add,
            )
        typer.echo(
            f"Saved selections for '{server_name}'. "
            "Run 'keywharf apply' to materialize the managed config."
        )
