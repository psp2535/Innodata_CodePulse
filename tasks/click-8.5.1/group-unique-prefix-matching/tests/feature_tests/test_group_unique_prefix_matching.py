"""Tests for opt-in unique-prefix resolution of subcommands."""

import pytest

import click


def _add(group, calls, name, hidden=False):
    """Register a command that records its own name in ``calls`` when run."""

    def callback():
        calls.append(name)

    group.add_command(click.Command(name, callback=callback, hidden=hidden))


def _make_cli(names=("status", "commit", "push"), hidden=(), **group_kwargs):
    calls = []
    cli = click.Group("cli", **group_kwargs)

    for name in names:
        _add(cli, calls, name)

    for name in hidden:
        _add(cli, calls, name, hidden=True)

    return cli, calls


AMBIGUOUS_ST = "Command 'st' is ambiguous. Possible matches: stash, status."


# --- Parameter, default, and unchanged default behaviour ---------------------


def test_parameter_default_and_storage():
    """Req 1: allow_prefix_matching defaults to False and is stored publicly."""
    assert click.Group("cli").allow_prefix_matching is False
    assert click.CommandCollection("cc").allow_prefix_matching is False

    @click.group()
    def plain():
        pass

    assert plain.allow_prefix_matching is False

    assert click.Group("cli", allow_prefix_matching=True).allow_prefix_matching
    assert click.CommandCollection(
        "cc", allow_prefix_matching=True
    ).allow_prefix_matching

    @click.group(allow_prefix_matching=True)
    def enabled():
        pass

    assert enabled.allow_prefix_matching is True


def test_prefix_not_matched_by_default(runner):
    """Req 1: without the flag, abbreviations are rejected as before."""
    cli, calls = _make_cli()

    result = runner.invoke(cli, ["st"])
    assert result.exit_code == 2
    assert "No such command" in result.output
    assert calls == []

    result = runner.invoke(cli, ["status"])
    assert result.exit_code == 0, result.output
    assert calls == ["status"]


def test_attribute_set_after_construction(runner):
    """Req 1: setting the attribute after construction takes effect."""
    cli, calls = _make_cli()
    cli.allow_prefix_matching = True

    result = runner.invoke(cli, ["st"])
    assert result.exit_code == 0, result.output
    assert calls == ["status"]


# --- Unique prefix resolution ------------------------------------------------


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("s", "status"),
        ("stat", "status"),
        ("statu", "status"),
        ("c", "commit"),
        ("comm", "commit"),
        ("p", "push"),
    ],
)
def test_unique_prefix_invokes_command(runner, token, expected):
    """Req 4: a prefix identifying exactly one command invokes it."""
    cli, calls = _make_cli(allow_prefix_matching=True)

    result = runner.invoke(cli, [token])
    assert result.exit_code == 0, result.output
    assert calls == [expected]


def test_exact_match_wins_over_longer_names(runner):
    """Req 2: an exact name wins even if it prefixes other commands."""
    cli, calls = _make_cli(("stat", "status"), allow_prefix_matching=True)

    result = runner.invoke(cli, ["stat"])
    assert result.exit_code == 0, result.output
    assert calls == ["stat"]

    calls.clear()
    result = runner.invoke(cli, ["statu"])
    assert result.exit_code == 0, result.output
    assert calls == ["status"]

    calls.clear()
    result = runner.invoke(cli, ["sta"])
    assert result.exit_code == 2
    assert "Command 'sta' is ambiguous. Possible matches: stat, status." in (
        result.output
    )
    assert calls == []


def test_resolve_command_returns_full_name():
    """Req 4: resolve_command returns the full canonical name and rest args."""
    cli, _calls = _make_cli(allow_prefix_matching=True)
    ctx = click.Context(cli, info_name="cli")

    name, cmd, rest = cli.resolve_command(ctx, ["sta", "--force", "x"])
    assert name == "status"
    assert cmd is cli.commands["status"]
    assert rest == ["--force", "x"]


def test_subcontext_uses_full_name(runner):
    """Req 4: info_name, command_path and invoked_subcommand use the full name."""
    seen = {}

    @click.group(allow_prefix_matching=True)
    @click.pass_context
    def cli(ctx):
        seen["invoked"] = ctx.invoked_subcommand

    @cli.command()
    @click.argument("target")
    @click.pass_context
    def status(ctx, target):
        seen["info_name"] = ctx.info_name
        seen["path"] = ctx.command_path
        seen["target"] = target

    @cli.command()
    def commit():
        pass

    result = runner.invoke(cli, ["stat", "origin"], prog_name="tool")
    assert result.exit_code == 0, result.output
    assert seen == {
        "invoked": "status",
        "info_name": "status",
        "path": "tool status",
        "target": "origin",
    }


def test_default_map_uses_full_name(runner):
    """Req 4: default_map lookups for the subcommand use the full name."""
    seen = []

    @click.group(allow_prefix_matching=True)
    def cli():
        pass

    @cli.command()
    @click.option("--level", default="low")
    def status(level):
        seen.append(level)

    result = runner.invoke(cli, ["sta"], default_map={"status": {"level": "high"}})
    assert result.exit_code == 0, result.output
    assert seen == ["high"]


# --- Ambiguous prefixes ------------------------------------------------------


def test_ambiguous_prefix_errors(runner):
    """Req 5: an ambiguous prefix fails with exit code 2 and lists matches."""
    cli, calls = _make_cli(("status", "stash", "commit"), allow_prefix_matching=True)

    result = runner.invoke(cli, ["st"])
    assert result.exit_code == 2
    assert f"Error: {AMBIGUOUS_ST}" in result.output
    assert calls == []


def test_ambiguous_candidates_sorted_and_usage_error():
    """Req 5: a UsageError is raised with candidates sorted by name."""

    class InsertionOrderGroup(click.Group):
        def list_commands(self, ctx):
            return list(self.commands)

    calls = []
    cli = InsertionOrderGroup("cli", allow_prefix_matching=True)

    for name in ("status", "stash", "start", "commit"):
        _add(cli, calls, name)

    ctx = click.Context(cli, info_name="cli")

    with pytest.raises(click.UsageError) as exc_info:
        cli.resolve_command(ctx, ["st"])

    assert exc_info.value.format_message() == (
        "Command 'st' is ambiguous. Possible matches: start, stash, status."
    )


def test_ambiguous_message_uses_typed_token(runner):
    """Req 5: the error quotes the token as typed, before normalization."""
    cli, calls = _make_cli(
        ("status", "stash"),
        allow_prefix_matching=True,
        context_settings={"token_normalize_func": str.lower},
    )

    result = runner.invoke(cli, ["ST"])
    assert result.exit_code == 2
    assert "Command 'ST' is ambiguous. Possible matches: stash, status." in (
        result.output
    )
    assert calls == []


# --- No candidate ------------------------------------------------------------


@pytest.mark.parametrize("token", ["xyz", "statusx"])
def test_no_candidate_error_unchanged(runner, token):
    """Req 6: with no candidate the existing No such command error is shown."""
    enabled, _calls_on = _make_cli(allow_prefix_matching=True)
    disabled, _calls_off = _make_cli()

    result_on = runner.invoke(enabled, [token])
    result_off = runner.invoke(disabled, [token])

    assert result_on.exit_code == 2
    assert result_off.exit_code == 2
    assert "No such command" in result_on.output
    assert result_on.output == result_off.output


def test_empty_token_is_not_a_prefix(runner):
    """Req 3: an empty token is never treated as a prefix."""
    cli, calls = _make_cli(("status",), allow_prefix_matching=True)

    result = runner.invoke(cli, [""])
    assert result.exit_code == 2
    assert "No such command" in result.output
    assert calls == []


# --- Interaction with token_normalize_func -----------------------------------


def test_token_normalize_func_applies_to_candidates(runner):
    """Req 3: the token and candidate names are both normalized."""
    cli, calls = _make_cli(
        ("Status", "Commit"),
        allow_prefix_matching=True,
        context_settings={"token_normalize_func": str.lower},
    )

    for token, expected in [("ST", "Status"), ("sta", "Status"), ("Co", "Commit")]:
        calls.clear()
        result = runner.invoke(cli, [token])
        assert result.exit_code == 0, result.output
        assert calls == [expected]

    ctx = click.Context(cli, info_name="cli", token_normalize_func=str.lower)
    name, cmd, rest = cli.resolve_command(ctx, ["ST"])
    assert name == "Status"
    assert cmd is cli.commands["Status"]
    assert rest == []


# --- Hidden commands ---------------------------------------------------------


def test_hidden_command_requires_exact_name(runner):
    """Req 7: a hidden command is not reachable by a prefix."""
    cli, calls = _make_cli(("status",), hidden=("secret",), allow_prefix_matching=True)

    result = runner.invoke(cli, ["sec"])
    assert result.exit_code == 2
    assert "No such command" in result.output
    assert calls == []

    result = runner.invoke(cli, ["secret"])
    assert result.exit_code == 0, result.output
    assert calls == ["secret"]


def test_hidden_command_not_counted_as_candidate(runner):
    """Req 7: a hidden command does not make a prefix ambiguous."""
    cli, calls = _make_cli(("deploy",), hidden=("debug",), allow_prefix_matching=True)

    result = runner.invoke(cli, ["de"])
    assert result.exit_code == 0, result.output
    assert calls == ["deploy"]


# --- Chain mode, CommandCollection, nested groups ----------------------------


def test_chain_mode(runner):
    """Req 8: each chained token is resolved by prefix the same way."""
    cli, calls = _make_cli(
        ("status", "stash", "commit"), allow_prefix_matching=True, chain=True
    )

    result = runner.invoke(cli, ["stat", "co", "stas"])
    assert result.exit_code == 0, result.output
    assert calls == ["status", "commit", "stash"]

    calls.clear()
    result = runner.invoke(cli, ["co", "st"])
    assert result.exit_code == 2
    assert AMBIGUOUS_ST in result.output
    assert calls == []


def test_command_collection(runner):
    """Req 9: CommandCollection takes candidates from all its sources."""
    calls = []
    g1 = click.Group("g1")
    _add(g1, calls, "status")
    g2 = click.Group("g2")
    _add(g2, calls, "stash")
    _add(g2, calls, "commit")
    cli = click.CommandCollection("cli", sources=[g1, g2], allow_prefix_matching=True)

    result = runner.invoke(cli, ["co"])
    assert result.exit_code == 0, result.output
    assert calls == ["commit"]

    calls.clear()
    result = runner.invoke(cli, ["statu"])
    assert result.exit_code == 0, result.output
    assert calls == ["status"]

    calls.clear()
    result = runner.invoke(cli, ["st"])
    assert result.exit_code == 2
    assert AMBIGUOUS_ST in result.output
    assert calls == []


def test_nested_groups_have_own_setting(runner):
    """Req 10: the flag applies only to the group it is set on."""
    calls = []

    @click.group(allow_prefix_matching=True)
    def outer():
        pass

    @outer.group()
    def remote():
        pass

    _add(remote, calls, "add")

    assert remote.allow_prefix_matching is False

    result = runner.invoke(outer, ["rem", "add"])
    assert result.exit_code == 0, result.output
    assert calls == ["add"]

    calls.clear()
    result = runner.invoke(outer, ["rem", "ad"])
    assert result.exit_code == 2
    assert "No such command" in result.output
    assert calls == []

    @click.group()
    def outer2():
        pass

    @outer2.group("remote", allow_prefix_matching=True)
    def remote2():
        pass

    _add(remote2, calls, "add")

    result = runner.invoke(outer2, ["remote", "ad"])
    assert result.exit_code == 0, result.output
    assert calls == ["add"]

    calls.clear()
    result = runner.invoke(outer2, ["rem", "add"])
    assert result.exit_code == 2
    assert "No such command" in result.output
    assert calls == []


# --- Shell completion --------------------------------------------------------


def test_shell_completion_unchanged():
    """Req 11: completion lists full names; ambiguous prefixes do not raise."""
    from click.shell_completion import ShellComplete

    cli, _calls = _make_cli(("status", "stash", "commit"), allow_prefix_matching=True)
    comp = ShellComplete(cli, {}, "cli", "_CLI_COMPLETE")

    values = [item.value for item in comp.get_completions([], "st")]
    assert values == ["stash", "status"]

    # An ambiguous prefix already on the command line must not raise.
    items = comp.get_completions(["st"], "")
    assert isinstance(items, list)
