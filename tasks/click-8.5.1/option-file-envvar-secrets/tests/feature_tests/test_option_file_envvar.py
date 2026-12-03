import os

import pytest

import click

FILE_VAR = "CLICKFE_TOKEN_FILE"
PLAIN_VAR = "CLICKFE_TOKEN"

# Arbitrary test data values (not user-visible strings defined by click).
FILE_VALUE = "from-file"
ENV_VALUE = "from-env"
MAP_VALUE = "from-map"
DEFAULT_VALUE = "from-default"
CLI_VALUE = "from-cli"
TYPED_VALUE = "typed-value"
UNICODE_VALUE = "pässwörd-密码"

READ_ERROR = "Could not read file '{path}' named by environment variable '{name}'."


def _write(tmp_path, data, name="secret"):
    path = tmp_path / name
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.write_bytes(data)
    return str(path)


def _token_cli(**option_kwargs):
    seen = {}

    @click.command()
    @click.option("--token", **option_kwargs)
    @click.pass_context
    def cli(ctx, token):
        seen["token"] = token
        seen["source"] = ctx.get_parameter_source("token")

    return cli, seen


# --- Constructor, attribute and introspection ------------------------------


def test_attribute_and_info_dict():
    """Req 1, 10: file_envvar is stored on the option and reported by to_info_dict."""
    opt = click.Option(["--t"])
    assert opt.file_envvar is None
    assert "file_envvar" not in opt.to_info_dict()

    opt = click.Option(["--t"], file_envvar="T_FILE")
    assert opt.file_envvar == "T_FILE"
    assert opt.to_info_dict()["file_envvar"] == "T_FILE"

    opt = click.Option(["--t"], file_envvar=["A_FILE", "B_FILE"])
    assert list(opt.file_envvar) == ["A_FILE", "B_FILE"]
    assert list(opt.to_info_dict()["file_envvar"]) == ["A_FILE", "B_FILE"]

    @click.command()
    @click.option("--t", file_envvar="T_FILE")
    def cli(t):
        pass

    assert cli.params[0].file_envvar == "T_FILE"


# --- Lookup of the variable ------------------------------------------------


def test_reads_value_from_file(runner, tmp_path):
    """Req 1, 4: the value is read from the file named by file_envvar."""
    path = _write(tmp_path, FILE_VALUE + "\n")
    cli, seen = _token_cli(file_envvar=FILE_VAR)
    result = runner.invoke(cli, [], env={FILE_VAR: path, PLAIN_VAR: None})
    assert result.exit_code == 0, result.output
    assert seen["token"] == FILE_VALUE


@pytest.mark.parametrize(
    ("first_state", "expected"),
    [("unset", "b-value"), ("empty", "b-value"), ("set", "a-value")],
)
def test_sequence_uses_first_set_nonempty(runner, tmp_path, first_state, expected):
    """Req 2: with a sequence, the first set and non-empty variable is used."""
    path_a = _write(tmp_path, "a-value\n", "a")
    path_b = _write(tmp_path, "b-value\n", "b")
    first = {"unset": None, "empty": "", "set": path_a}[first_state]
    cli, seen = _token_cli(file_envvar=["CLICKFE_A_FILE", "CLICKFE_B_FILE"])
    result = runner.invoke(
        cli,
        [],
        env={"CLICKFE_A_FILE": first, "CLICKFE_B_FILE": path_b, PLAIN_VAR: None},
    )
    assert result.exit_code == 0, result.output
    assert seen["token"] == expected


def test_empty_variable_treated_as_unset(runner):
    """Req 2: an empty variable value is ignored and the default is used."""
    cli, seen = _token_cli(default=DEFAULT_VALUE, file_envvar=FILE_VAR)
    result = runner.invoke(cli, [], env={FILE_VAR: "", PLAIN_VAR: None})
    assert result.exit_code == 0, result.output
    assert seen["token"] == DEFAULT_VALUE
    assert seen["source"] is click.ParameterSource.DEFAULT


# --- Precedence -------------------------------------------------------------


def test_commandline_wins_and_file_not_read(runner, tmp_path):
    """Req 3: a command line value wins and the file is not opened."""
    missing = str(tmp_path / "does-not-exist")
    cli, seen = _token_cli(file_envvar=FILE_VAR)
    result = runner.invoke(cli, ["--token", CLI_VALUE], env={FILE_VAR: missing})
    assert result.exit_code == 0, result.output
    assert seen["token"] == CLI_VALUE
    assert seen["source"] is click.ParameterSource.COMMANDLINE


@pytest.mark.parametrize("auto", [False, True])
def test_envvar_beats_file_envvar(runner, tmp_path, auto):
    """Req 3: explicit and automatic envvars take precedence over file_envvar."""
    path = _write(tmp_path, FILE_VALUE + "\n")
    kwargs = {"file_envvar": FILE_VAR}
    extra = {}
    if auto:
        extra["auto_envvar_prefix"] = "CLICKFE"
    else:
        kwargs["envvar"] = PLAIN_VAR
    cli, seen = _token_cli(**kwargs)

    result = runner.invoke(cli, [], env={PLAIN_VAR: ENV_VALUE, FILE_VAR: path}, **extra)
    assert result.exit_code == 0, result.output
    assert seen["token"] == ENV_VALUE

    seen.clear()
    missing = str(tmp_path / "missing")
    result = runner.invoke(
        cli, [], env={PLAIN_VAR: ENV_VALUE, FILE_VAR: missing}, **extra
    )
    assert result.exit_code == 0, result.output
    assert seen["token"] == ENV_VALUE


def test_file_envvar_beats_default_map_and_default(runner, tmp_path):
    """Req 3: file_envvar takes precedence over default_map and default."""
    path = _write(tmp_path, FILE_VALUE + "\n")
    cli, seen = _token_cli(default=DEFAULT_VALUE, file_envvar=FILE_VAR)

    result = runner.invoke(
        cli,
        [],
        env={FILE_VAR: path, PLAIN_VAR: None},
        default_map={"token": MAP_VALUE},
    )
    assert result.exit_code == 0, result.output
    assert seen["token"] == FILE_VALUE

    seen.clear()
    result = runner.invoke(
        cli,
        [],
        env={FILE_VAR: None, PLAIN_VAR: None},
        default_map={"token": MAP_VALUE},
    )
    assert result.exit_code == 0, result.output
    assert seen["token"] == MAP_VALUE
    assert seen["source"] is click.ParameterSource.DEFAULT_MAP

    seen.clear()
    result = runner.invoke(cli, [], env={FILE_VAR: path, PLAIN_VAR: None})
    assert result.exit_code == 0, result.output
    assert seen["token"] == FILE_VALUE


def test_prompt_only_when_file_envvar_unset(runner, tmp_path):
    """Req 3: a set file_envvar suppresses the prompt; unset still prompts."""
    path = _write(tmp_path, FILE_VALUE + "\n")
    cli, seen = _token_cli(prompt=True, file_envvar=FILE_VAR)

    result = runner.invoke(
        cli, [], input=TYPED_VALUE + "\n", env={FILE_VAR: path, PLAIN_VAR: None}
    )
    assert result.exit_code == 0, result.output
    assert result.output == ""
    assert seen["token"] == FILE_VALUE
    assert seen["source"] is click.ParameterSource.ENVIRONMENT

    seen.clear()
    result = runner.invoke(
        cli, [], input=TYPED_VALUE + "\n", env={FILE_VAR: None, PLAIN_VAR: None}
    )
    assert result.exit_code == 0, result.output
    assert seen["token"] == TYPED_VALUE
    assert seen["source"] is click.ParameterSource.PROMPT


# --- File contents ------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"abc\n", "abc"),
        (b"abc\r\n", "abc"),
        (b"abc", "abc"),
        (b"abc\n\n", "abc\n"),
        (b" abc \n", " abc "),
        (b"a\r\nb\r\n", "a\r\nb"),
    ],
)
def test_exactly_one_trailing_newline_removed(runner, tmp_path, data, expected):
    """Req 4: exactly one trailing newline or CRLF is removed, nothing else."""
    path = _write(tmp_path, data)
    cli, seen = _token_cli(file_envvar=FILE_VAR)
    result = runner.invoke(cli, [], env={FILE_VAR: path, PLAIN_VAR: None})
    assert result.exit_code == 0, result.output
    assert seen["token"] == expected


def test_file_decoded_as_utf8(runner, tmp_path):
    """Req 4: the file is decoded as UTF-8 regardless of locale."""
    path = _write(tmp_path, UNICODE_VALUE.encode("utf-8") + b"\n")
    cli, seen = _token_cli(file_envvar=FILE_VAR)
    result = runner.invoke(cli, [], env={FILE_VAR: path, PLAIN_VAR: None})
    assert result.exit_code == 0, result.output
    assert seen["token"] == UNICODE_VALUE


@pytest.mark.parametrize("data", [b"", b"\n"])
def test_empty_file_gives_empty_string(runner, tmp_path, data):
    """Req 4, 7: an empty file yields the empty string from the environment."""
    path = _write(tmp_path, data)
    cli, seen = _token_cli(default=DEFAULT_VALUE, file_envvar=FILE_VAR)
    result = runner.invoke(cli, [], env={FILE_VAR: path, PLAIN_VAR: None})
    assert result.exit_code == 0, result.output
    assert seen["token"] == ""
    assert seen["source"] is click.ParameterSource.ENVIRONMENT


# --- Splitting and type conversion -------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "data", "expected"),
    [
        ({"multiple": True}, b"a b  c\n", ("a", "b", "c")),
        ({"nargs": 2, "type": int}, b"1 2\n", (1, 2)),
        ({"multiple": True, "nargs": 2, "type": int}, b"1 2 3 4\n", ((1, 2), (3, 4))),
        (
            {"multiple": True, "type": click.Path()},
            os.pathsep.join(["x", "y"]).encode() + b"\n",
            ("x", "y"),
        ),
    ],
)
def test_multi_value_options_split(runner, tmp_path, kwargs, data, expected):
    """Req 5: multiple/nargs options split the content like an envvar value."""
    path = _write(tmp_path, data)
    seen = {}

    @click.command()
    @click.option("--vals", file_envvar="CLICKFE_VALS_FILE", **kwargs)
    def cli(vals):
        seen["vals"] = vals

    result = runner.invoke(
        cli, [], env={"CLICKFE_VALS_FILE": path, "CLICKFE_VALS": None}
    )
    assert result.exit_code == 0, result.output
    assert seen["vals"] == expected


def test_type_conversion(runner, tmp_path):
    """Req 5: the content is converted by the option's type, errors as usual."""
    seen = {}

    @click.command()
    @click.option("--port", type=int, file_envvar="CLICKFE_PORT_FILE")
    @click.option("--debug/--no-debug", file_envvar="CLICKFE_DEBUG_FILE")
    def cli(port, debug):
        seen["port"] = port
        seen["debug"] = debug

    good = _write(tmp_path, b"42\n", "port")
    flag = _write(tmp_path, b"true\n", "debug")
    result = runner.invoke(
        cli, [], env={"CLICKFE_PORT_FILE": good, "CLICKFE_DEBUG_FILE": flag}
    )
    assert result.exit_code == 0, result.output
    assert seen == {"port": 42, "debug": True}

    seen.clear()
    bad = _write(tmp_path, b"abc\n", "bad")
    result = runner.invoke(
        cli, [], env={"CLICKFE_PORT_FILE": bad, "CLICKFE_DEBUG_FILE": None}
    )
    assert result.exit_code == 2
    assert "Invalid value for '--port'" in result.output
    assert seen == {}


# --- Read errors --------------------------------------------------------------


@pytest.mark.parametrize("kind", ["missing", "directory", "invalid_utf8"])
def test_unreadable_file_error(runner, tmp_path, kind):
    """Req 6: unreadable files fail with the exact message and exit code 2."""
    if kind == "missing":
        path = str(tmp_path / "missing.txt")
    elif kind == "directory":
        directory = tmp_path / "adir"
        directory.mkdir()
        path = str(directory)
    else:
        path = _write(tmp_path, b"\xff\xfa\xfb")

    ran = []

    @click.command()
    @click.option("--password", file_envvar="CLICKFE_PASSWORD_FILE")
    def cli(password):
        ran.append(True)

    result = runner.invoke(
        cli, [], env={"CLICKFE_PASSWORD_FILE": path, "CLICKFE_PASSWORD": None}
    )
    assert result.exit_code == 2
    assert not ran
    assert "Invalid value for '--password'" in result.output
    assert READ_ERROR.format(path=path, name="CLICKFE_PASSWORD_FILE") in result.output


def test_unreadable_file_raises_bad_parameter(runner, tmp_path):
    """Req 6: the read error is a click.BadParameter."""
    path = str(tmp_path / "missing.txt")

    @click.command()
    @click.option("--password", file_envvar="CLICKFE_PASSWORD_FILE")
    def cli(password):
        pass

    result = runner.invoke(
        cli,
        [],
        env={"CLICKFE_PASSWORD_FILE": path, "CLICKFE_PASSWORD": None},
        standalone_mode=False,
    )
    assert isinstance(result.exception, click.BadParameter)
    assert READ_ERROR.format(path=path, name="CLICKFE_PASSWORD_FILE") in str(
        result.exception
    )


# --- Parameter source ---------------------------------------------------------


def test_parameter_source_is_environment(runner, tmp_path):
    """Req 7: values from file_envvar report ParameterSource.ENVIRONMENT."""
    path = _write(tmp_path, FILE_VALUE + "\n")
    cli, seen = _token_cli(default=DEFAULT_VALUE, file_envvar=FILE_VAR)
    result = runner.invoke(cli, [], env={FILE_VAR: path, PLAIN_VAR: None})
    assert result.exit_code == 0, result.output
    assert seen["source"] is click.ParameterSource.ENVIRONMENT


# --- Help -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        (
            {"envvar": "DB_PASSWORD", "file_envvar": "DB_PASSWORD_FILE"},
            "[env var: DB_PASSWORD; file env var: DB_PASSWORD_FILE]",
        ),
        (
            {
                "envvar": "A",
                "file_envvar": ["A_FILE", "B_FILE"],
                "default": "x",
                "show_default": True,
            },
            "[env var: A; file env var: A_FILE, B_FILE; default: x]",
        ),
        ({"file_envvar": "T_FILE"}, "[file env var: T_FILE]"),
        (
            {"file_envvar": "T_FILE", "required": True},
            "[file env var: T_FILE; required]",
        ),
        (
            {"file_envvar": "T_FILE", "help": "Secret."},
            "Secret.  [file env var: T_FILE]",
        ),
    ],
)
def test_help_shows_file_envvar(kwargs, expected):
    """Req 8: show_envvar adds a 'file env var' item after the env var item."""
    opt = click.Option(["--token"], show_envvar=True, **kwargs)
    ctx = click.Context(click.Command("cli"))
    assert opt.get_help_record(ctx)[1] == expected


def test_help_hides_file_envvar_without_show_envvar(runner):
    """Req 8: without show_envvar nothing about file_envvar is displayed."""
    opt = click.Option(["--token"], envvar="A", file_envvar="A_FILE")
    ctx = click.Context(click.Command("cli"))
    assert "file env var" not in opt.get_help_record(ctx)[1]

    cli, _ = _token_cli(file_envvar="A_FILE", help="Secret.")
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "file env var" not in result.output
    assert "A_FILE" not in result.output


# --- Auto envvar prefix ---------------------------------------------------------


def test_file_envvar_not_derived_from_auto_prefix(runner, tmp_path):
    """Req 9: auto_envvar_prefix never produces a *_FILE variable."""
    path = _write(tmp_path, FILE_VALUE + "\n")
    cli, seen = _token_cli(default=DEFAULT_VALUE)
    result = runner.invoke(
        cli,
        [],
        auto_envvar_prefix="APP",
        env={"APP_TOKEN_FILE": path, "APP_TOKEN": None},
    )
    assert result.exit_code == 0, result.output
    assert seen["token"] == DEFAULT_VALUE
    assert seen["source"] is click.ParameterSource.DEFAULT

    opt = click.Option(["--token"], show_envvar=True)
    ctx = click.Context(click.Command("cli"), auto_envvar_prefix="APP")
    assert opt.get_help_record(ctx)[1] == "[env var: APP_TOKEN]"


# --- Compatibility --------------------------------------------------------------


def test_unused_feature_keeps_existing_behaviour(runner, tmp_path):
    """Req 11: options without file_envvar behave exactly as before."""
    path = _write(tmp_path, FILE_VALUE + "\n")
    cli, seen = _token_cli(envvar=PLAIN_VAR)

    result = runner.invoke(cli, [], env={FILE_VAR: path, PLAIN_VAR: None})
    assert result.exit_code == 0, result.output
    assert seen["token"] is None

    seen.clear()
    result = runner.invoke(cli, [], env={FILE_VAR: path, PLAIN_VAR: ENV_VALUE})
    assert result.exit_code == 0, result.output
    assert seen["token"] == ENV_VALUE

    opt = click.Option(["--token"], envvar=PLAIN_VAR, show_envvar=True)
    ctx = click.Context(click.Command("cli"))
    assert opt.get_help_record(ctx)[1] == f"[env var: {PLAIN_VAR}]"
    assert opt.file_envvar is None


def test_unused_feature_info_dict_unchanged():
    """Req 10, 11: without file_envvar the info dict has no new key."""
    for opt in (
        click.Option(["--t"]),
        click.Option(["--flag/--no-flag"]),
        click.Option(["--n"], type=int, default=1, envvar="N"),
    ):
        assert "file_envvar" not in opt.to_info_dict()

    @click.command()
    @click.option("--a")
    @click.option("--b", file_envvar="T_FILE")
    def cli(a, b):
        pass

    with click.Context(cli) as ctx:
        params = {p["name"]: p for p in ctx.to_info_dict()["command"]["params"]}
    assert "file_envvar" not in params["a"]
    assert params["b"]["file_envvar"] == "T_FILE"


def test_unused_feature_missing_value_error_unchanged(runner, tmp_path):
    """Req 11: required options without any source still report missing."""
    missing = str(tmp_path / "nonexistent")

    @click.command()
    @click.option("--token", required=True)
    def cli(token):
        pass

    result = runner.invoke(cli, [], env={FILE_VAR: missing, PLAIN_VAR: None})
    assert result.exit_code == 2
    assert "Missing option '--token'" in result.output
    assert "Could not read file" not in result.output
