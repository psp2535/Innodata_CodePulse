import re

import pytest

import click

_ROW = re.compile(r"^( +)(\S.*?)( {2,})(\S.*)$")


def _sections(output):
    """Split help output into a list of (heading, row lines) pairs."""
    sections = []
    current = None
    for line in output.splitlines():
        if not line.strip():
            current = None
        elif not line[0].isspace() and line.endswith(":"):
            current = (line[:-1], [])
            sections.append(current)
        elif current is not None:
            current[1].append(line)
    return sections


def _headings(output):
    return [heading for heading, _ in _sections(output)]


def _names(output, heading):
    for name, lines in _sections(output):
        if name == heading:
            return [line.split()[0] for line in lines]
    raise AssertionError(f"section {heading!r} not found in:\n{output}")


def _assert_own_column(lines):
    """Help text starts right after the widest term of this section."""
    matches = [_ROW.match(line) for line in lines]
    assert all(matches), lines
    indent = len(matches[0].group(1))
    widest = max(len(m.group(2)) for m in matches)
    columns = {m.start(4) for m in matches}
    assert columns == {indent + widest + 2}, lines
    return columns.pop()


def _example_cli():
    @click.command(epilog="See the docs for more.")
    @click.option("--verbose", is_flag=True, help="Be loud.")
    @click.option("--host", help="Server host.", help_group="Network")
    @click.option("--port", type=int, help="Server port.", help_group="Network")
    @click.option("--token", help="API token.", help_group="Auth")
    def cli(verbose, host, port, token):
        pass

    return cli


# --- Construction and validation -----------------------------------------


def test_help_group_defaults_to_none_and_is_stored():
    """Req 1: Option accepts help_group, defaults to None, stores it."""
    assert click.Option(["--x"]).help_group is None
    assert click.Option(["--x"], help_group="Network").help_group == "Network"


def test_help_group_through_decorator():
    """Req 1: @click.option forwards help_group to the Option."""

    @click.command()
    @click.option("--host", help_group="Network")
    @click.option("--name")
    def cli(host, name):
        pass

    by_name = {p.name: p for p in cli.params}
    assert by_name["host"].help_group == "Network"
    assert by_name["name"].help_group is None


def test_empty_help_group_raises():
    """Req 2: an empty help_group raises ValueError with the exact message."""
    message = "'help_group' must be a non-empty string or None."

    with pytest.raises(ValueError) as exc_info:
        click.Option(["--x"], help_group="")

    assert str(exc_info.value) == message

    with pytest.raises(ValueError, match="non-empty string or None"):

        @click.option("--y", help_group="")
        def f(y):
            pass


# --- Section layout ------------------------------------------------------


def test_spec_example_layout(runner):
    """Req 3, 4, 5: the documented example renders its sections as specified."""
    result = runner.invoke(_example_cli(), ["--help"])
    assert result.exit_code == 0
    out = result.output
    lines = out.splitlines()

    assert "Options:" in lines
    assert "Network:" in lines
    assert "Auth:" in lines
    assert "  --verbose  Be loud." in lines
    assert "  --help     Show this message and exit." in lines
    assert "  --host TEXT     Server host." in lines
    assert "  --port INTEGER  Server port." in lines
    assert "  --token TEXT  API token." in lines
    assert _headings(out) == ["Options", "Network", "Auth"]


def test_group_sections_after_options_before_epilog(runner):
    """Req 4: group sections are written right after Options, before epilog."""
    result = runner.invoke(_example_cli(), ["--help"])
    out = result.output
    assert (
        out.index("Options:")
        < out.index("Network:")
        < out.index("Auth:")
        < out.index("See the docs for more.")
    )


def test_grouped_options_leave_options_section(runner):
    """Req 3, 4: grouped options move out of Options; ungrouped ones stay."""

    @click.command()
    @click.option("--verbose", is_flag=True, help="Be loud.")
    @click.option("--host", help="Server host.", help_group="Network")
    @click.option("--port", type=int, help="Server port.", help_group="Network")
    def cli(verbose, host, port):
        pass

    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert _headings(result.output) == ["Options", "Network"]
    assert _names(result.output, "Options") == ["--verbose", "--help"]
    assert _names(result.output, "Network") == ["--host", "--port"]


def test_sections_ordered_by_first_appearance(runner):
    """Req 4: sections ordered by first appearance; declaration order inside."""

    @click.command()
    @click.option("--a", help="A.", help_group="Zeta")
    @click.option("--b", help="B.", help_group="Alpha")
    @click.option("--c", help="C.")
    @click.option("--d", help="D.", help_group="Zeta")
    @click.option("--e", help="E.", help_group="Alpha")
    def cli(a, b, c, d, e):
        pass

    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert _headings(result.output) == ["Options", "Zeta", "Alpha"]
    assert _names(result.output, "Options") == ["--c", "--help"]
    assert _names(result.output, "Zeta") == ["--a", "--d"]
    assert _names(result.output, "Alpha") == ["--b", "--e"]


def test_column_widths_are_per_section(runner):
    """Req 5: each section computes its left-column width from its own rows."""

    @click.command()
    @click.option("--x", help="X help.")
    @click.option("--very-long-option-name", help="Long.", help_group="Advanced")
    @click.option("--y", help="Y help.", help_group="Short")
    def cli(x, very_long_option_name, y):
        pass

    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    sections = dict(_sections(result.output))
    assert list(sections) == ["Options", "Advanced", "Short"]

    options_col = _assert_own_column(sections["Options"])
    advanced_col = _assert_own_column(sections["Advanced"])
    short_col = _assert_own_column(sections["Short"])
    assert options_col < advanced_col
    assert short_col < advanced_col


# --- Hidden options and empty sections -----------------------------------


def test_hidden_grouped_option_not_listed(runner):
    """Req 6: hidden options are skipped inside a group section."""

    @click.command()
    @click.option("--host", help="Server host.", help_group="Network")
    @click.option("--secret-port", hidden=True, help_group="Network")
    def cli(host, secret_port):
        pass

    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert _headings(result.output) == ["Options", "Network"]
    assert _names(result.output, "Network") == ["--host"]
    listed = {
        line.split()[0] for _, lines in _sections(result.output) for line in lines
    }
    assert listed == {"--host", "--help"}


def test_group_with_only_hidden_options_has_no_section(runner):
    """Req 6: a group without visible options produces no section."""

    @click.command()
    @click.option("--name", help="Name.")
    @click.option("--token", hidden=True, help_group="Secret")
    def cli(name, token):
        pass

    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert _headings(result.output) == ["Options"]
    assert _names(result.output, "Options") == ["--name", "--help"]


def test_all_grouped_options_section_keeps_help(runner):
    """Req 3, 6: with every user option grouped, Options holds the help option."""

    @click.command()
    @click.option("--host", help="Server host.", help_group="Network")
    def cli(host):
        pass

    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert _headings(result.output) == ["Options", "Network"]
    assert _names(result.output, "Options") == ["--help"]
    assert _names(result.output, "Network") == ["--host"]


def test_options_section_omitted_when_empty():
    """Req 6: Options section is omitted only when it has no rows."""

    @click.command(add_help_option=False)
    @click.option("--host", help="Server host.", help_group="Network")
    def cli(host):
        pass

    with click.Context(cli, info_name="cli") as ctx:
        text = cli.get_help(ctx)

    assert "Options:" not in text
    assert _headings(text) == ["Network"]
    assert _names(text, "Network") == ["--host"]


# --- Interaction with groups and arguments -------------------------------


def test_commands_section_after_group_sections(runner):
    """Req 7: Commands section follows all option sections for a Group."""

    @click.group()
    @click.option("--debug", is_flag=True, help="Debug.")
    @click.option("--host", help="Server host.", help_group="Network")
    @click.option("--token", help="API token.", help_group="Auth")
    def cli(debug, host, token):
        pass

    @cli.command()
    def sync():
        """Sync things."""

    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert _headings(result.output) == ["Options", "Network", "Auth", "Commands"]
    assert _names(result.output, "Commands") == ["sync"]


def test_positional_arguments_section_unchanged(runner):
    """Req 7: Positional arguments section keeps its content and position."""

    def make(group):
        @click.command()
        @click.argument("src", help="Source file.")
        @click.option("--host", help="Server host.", help_group=group)
        def cli(src, host):
            pass

        return cli

    grouped = runner.invoke(make("Network"), ["--help"])
    plain = runner.invoke(make(None), ["--help"])
    assert grouped.exit_code == 0
    assert plain.exit_code == 0
    assert _headings(grouped.output) == ["Positional arguments", "Options", "Network"]
    assert (
        dict(_sections(grouped.output))["Positional arguments"]
        == dict(_sections(plain.output))["Positional arguments"]
    )


def test_help_group_does_not_affect_parsing(runner):
    """Req 8: grouped options parse and pass values as usual."""
    seen = {}

    @click.command()
    @click.option("--host", default="localhost", help_group="Network")
    @click.option("--port", type=int, help_group="Network")
    @click.option("--flag", is_flag=True, help_group="Misc")
    def cli(host, port, flag):
        seen.update(host=host, port=port, flag=flag)

    result = runner.invoke(cli, ["--port", "8080", "--flag"])
    assert result.exit_code == 0
    assert seen == {"host": "localhost", "port": 8080, "flag": True}

    result = runner.invoke(cli, ["--port", "nope"])
    assert result.exit_code == 2


# --- Compatibility --------------------------------------------------------


def test_command_help_unchanged_without_help_group():
    """Req 9: command help equals the classic single Options layout."""

    @click.command()
    @click.option("--name", help="Your name.")
    @click.option("-v", "--verbose", is_flag=True, help="Be loud.")
    @click.option("--secret", hidden=True)
    def cli(name, verbose, secret):
        pass

    with click.Context(cli, info_name="cli") as ctx:
        text = cli.get_help(ctx)
        formatter = ctx.make_formatter()
        formatter.write_usage(ctx.command_path, " ".join(cli.collect_usage_pieces(ctx)))
        rows = [p.get_help_record(ctx) for p in cli.get_params(ctx)]
        with formatter.section("Options"):
            formatter.write_dl([row for row in rows if row is not None])
        expected = formatter.getvalue().rstrip("\n")

    assert text == expected


def test_group_help_unchanged_without_help_group():
    """Req 9: group help equals the classic Options then Commands layout."""

    @click.group()
    @click.option("--debug", is_flag=True, help="Debug mode.")
    def cli(debug):
        pass

    @cli.command()
    def sync():
        """Sync things."""

    with click.Context(cli, info_name="cli") as ctx:
        text = cli.get_help(ctx)
        formatter = ctx.make_formatter()
        formatter.write_usage(ctx.command_path, " ".join(cli.collect_usage_pieces(ctx)))
        with formatter.section("Options"):
            formatter.write_dl([p.get_help_record(ctx) for p in cli.get_params(ctx)])
        with formatter.section("Commands"):
            formatter.write_dl(
                [
                    (name, cli.get_command(ctx, name).get_short_help_str())
                    for name in cli.list_commands(ctx)
                ]
            )
        expected = formatter.getvalue().rstrip("\n")

    assert text == expected


def test_explicit_none_matches_default(runner):
    """Req 9: help_group=None renders exactly like omitting the argument."""

    def make(**kwargs):
        @click.command()
        @click.option("--name", help="Your name.", **kwargs)
        @click.option("--count", type=int, help="How many.", **kwargs)
        def cli(name, count):
            pass

        return cli

    explicit = runner.invoke(make(help_group=None), ["--help"])
    implicit = runner.invoke(make(), ["--help"])
    assert explicit.exit_code == 0
    assert explicit.output == implicit.output
    assert _headings(explicit.output) == ["Options"]


# --- Introspection --------------------------------------------------------


def test_to_info_dict_reports_set_help_group():
    """Req 10: Option.to_info_dict and Context.to_info_dict report a set help_group."""
    info = click.Option(["--x"], help_group="Network").to_info_dict()
    assert info["help_group"] == "Network"

    @click.command()
    @click.option("--host", help_group="Network")
    @click.option("--name")
    def cli(host, name):
        pass

    with click.Context(cli) as ctx:
        info = ctx.to_info_dict()

    params = {p["name"]: p for p in info["command"]["params"]}
    assert params["host"]["help_group"] == "Network"
    assert "help_group" not in params["name"]


def test_to_info_dict_omits_unset_help_group():
    """Req 10: the help_group key is absent when help_group is None."""
    plain = click.Option(["--x"])
    explicit_none = click.Option(["--x"], help_group=None)
    assert "help_group" not in plain.to_info_dict()
    assert plain.to_info_dict() == explicit_none.to_info_dict()
