import datetime

import pytest

import click

td = datetime.timedelta


def _capture(**option_kwargs):
    """Build a command with a ``--timeout`` option that records its value."""
    seen = {}

    @click.command()
    @click.option("--timeout", **option_kwargs)
    def cli(timeout):
        seen["value"] = timeout

    return cli, seen


# --- Public API and constructor ---------------------------------------------


def test_exported_top_level():
    """Req 1: Duration is exported as click.Duration and is a ParamType."""
    assert click.Duration is click.types.Duration
    assert isinstance(click.Duration(), click.ParamType)


@pytest.mark.parametrize("unit", ["sec", "M", "", "us", "H", "seconds"])
def test_invalid_default_unit_raises(unit):
    """Req 2: an unknown default_unit raises ValueError."""
    with pytest.raises(ValueError):
        click.Duration(default_unit=unit)


@pytest.mark.parametrize(
    ("unit", "text", "expected"),
    [
        ("s", "90", td(seconds=90)),
        ("ms", "250", td(milliseconds=250)),
        ("m", "90", td(minutes=90)),
        ("h", "1.5", td(minutes=90)),
        ("d", "2", td(days=2)),
        ("w", "1", td(weeks=1)),
    ],
)
def test_bare_number_uses_default_unit(unit, text, expected):
    """Req 2, 5: a bare number is interpreted with default_unit."""
    rv = click.Duration(default_unit=unit).convert(text, None, None)
    assert isinstance(rv, datetime.timedelta)
    assert rv == expected


# --- Parsing ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1h30m", td(minutes=90)),
        ("250ms", td(milliseconds=250)),
        ("1.5d", td(days=1, hours=12)),
        ("30m1h", td(minutes=90)),
        (
            "1w2d3h4m5s6ms",
            td(weeks=1, days=2, hours=3, minutes=4, seconds=5, milliseconds=6),
        ),
        ("0.5s", td(milliseconds=500)),
        ("1m30s", td(seconds=90)),
        ("1ms30s", td(seconds=30, milliseconds=1)),
        ("  90s  ", td(seconds=90)),
        ("90", td(seconds=90)),
    ],
)
def test_valid_strings_on_command_line(runner, text, expected):
    """Req 4, 5: compact duration strings parse into a summed timedelta."""
    cli, seen = _capture(type=click.Duration())
    result = runner.invoke(cli, [f"--timeout={text}"])
    assert result.exit_code == 0, result.output
    assert isinstance(seen["value"], datetime.timedelta)
    assert seen["value"] == expected


def test_timedelta_passthrough():
    """Req 3: a timedelta value is returned unchanged."""
    value = td(minutes=7, seconds=3)
    rv = click.Duration().convert(value, None, None)
    assert isinstance(rv, datetime.timedelta)
    assert rv == value


def test_non_string_values_converted_via_str():
    """Req 6: int/float values are converted with str() and parsed."""
    assert click.Duration().convert(90, None, None) == td(seconds=90)
    assert click.Duration(default_unit="m").convert(1.5, None, None) == td(seconds=90)


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("", "''"),
        ("   ", "''"),
        ("1x", "'1x'"),
        ("-5s", "'-5s'"),
        ("1H", "'1H'"),
        ("1M", "'1M'"),
        ("1h30", "'1h30'"),
        ("1h 30m", "'1h 30m'"),
        ("h", "'h'"),
        (".5s", "'.5s'"),
        ("1.s", "'1.s'"),
        ("1.5.2s", "'1.5.2s'"),
        ("abc", "'abc'"),
        ("  1x  ", "'1x'"),
        ("1h1h1x", "'1h1h1x'"),
    ],
)
def test_malformed_input_fails(runner, text, shown):
    """Req 8, 10: malformed input is a usage error with the generic message."""
    cli, _seen = _capture(type=click.Duration())
    result = runner.invoke(cli, [f"--timeout={text}"])
    assert result.exit_code == 2
    assert f"{shown} is not a valid duration." in result.output
    assert "is repeated" not in result.output


def test_huge_value_is_invalid():
    """Req 8: a value too large for timedelta is reported as invalid."""
    text = "9" * 30 + "w"
    with pytest.raises(click.BadParameter) as exc_info:
        click.Duration().convert(text, None, None)
    assert f"'{text}' is not a valid duration." in str(exc_info.value)


@pytest.mark.parametrize(
    ("text", "unit"),
    [("1h2h", "h"), ("5s1m5s", "s"), ("1ms2ms", "ms"), ("1m1m", "m")],
)
def test_repeated_unit_fails(runner, text, unit):
    """Req 7, 10: a repeated unit fails with the dedicated message."""
    cli, _seen = _capture(type=click.Duration())
    result = runner.invoke(cli, [f"--timeout={text}"])
    assert result.exit_code == 2
    assert (
        f"'{text}' is not a valid duration: unit '{unit}' is repeated."
        in result.output
    )


# --- Bounds -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [("10s", td(seconds=10)), ("1m", td(minutes=1)), ("10000ms", td(seconds=10))],
)
def test_bounds_are_inclusive(runner, text, expected):
    """Req 9: values equal to min or max are accepted."""
    cli, seen = _capture(type=click.Duration(min=td(seconds=10), max=td(minutes=1)))
    result = runner.invoke(cli, [f"--timeout={text}"])
    assert result.exit_code == 0, result.output
    assert seen["value"] == expected


def test_below_minimum_fails(runner):
    """Req 9, 10: a value below min fails with the minimum message."""
    cli, _seen = _capture(type=click.Duration(min=td(seconds=10), max=td(minutes=1)))
    result = runner.invoke(cli, ["--timeout=5s"])
    assert result.exit_code == 2
    assert "0:00:05 is shorter than the minimum duration of 0:00:10." in result.output
    assert "Invalid value for '--timeout'" in result.output


def test_above_maximum_fails(runner):
    """Req 9, 10: a value above max fails with the maximum message."""
    cli, _seen = _capture(type=click.Duration(min=td(seconds=10), max=td(minutes=1)))
    result = runner.invoke(cli, ["--timeout=2m"])
    assert result.exit_code == 2
    assert "0:02:00 is longer than the maximum duration of 0:01:00." in result.output


def test_bounds_apply_to_timedelta_values():
    """Req 3, 9: timedelta values are bounds-checked too."""
    ty = click.Duration(min=td(seconds=10), max=td(minutes=1))
    with pytest.raises(click.BadParameter) as exc_info:
        ty.convert(td(seconds=5), None, None)
    assert "0:00:05 is shorter than the minimum duration of 0:00:10." in str(
        exc_info.value
    )
    with pytest.raises(click.BadParameter) as exc_info:
        ty.convert(td(minutes=2), None, None)
    assert "0:02:00 is longer than the maximum duration of 0:01:00." in str(
        exc_info.value
    )
    assert ty.convert(td(minutes=1), None, None) == td(minutes=1)


# --- Metadata ---------------------------------------------------------------


def test_name_and_metavar_in_help(runner):
    """Req 11: name is 'duration' and help shows the DURATION metavar."""
    assert click.Duration().name == "duration"
    cli, _seen = _capture(type=click.Duration())
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "--timeout DURATION" in result.output


def test_to_info_dict():
    """Req 12: info dict includes default_unit and bounds in seconds."""
    info = click.Duration().to_info_dict()
    assert info["param_type"] == "Duration"
    assert info["name"] == "duration"
    assert info["default_unit"] == "s"
    assert info["min"] is None
    assert info["max"] is None

    info = click.Duration(
        default_unit="m", min=td(seconds=1.5), max=td(hours=1)
    ).to_info_dict()
    assert info["default_unit"] == "m"
    assert isinstance(info["min"], float) and info["min"] == 1.5
    assert isinstance(info["max"], float) and info["max"] == 3600.0


# --- Interactions -----------------------------------------------------------


@pytest.mark.parametrize(
    ("default", "expected"),
    [
        ("1h30m", td(minutes=90)),
        (td(minutes=5), td(minutes=5)),
        (90, td(seconds=90)),
    ],
)
def test_defaults_are_converted(runner, default, expected):
    """Req 3, 6, 13: string, timedelta and numeric defaults convert."""
    cli, seen = _capture(type=click.Duration(), default=default)
    result = runner.invoke(cli, [])
    assert result.exit_code == 0, result.output
    assert seen["value"] == expected


def test_envvar_and_multiple(runner):
    """Req 13: envvar values and multiple=True are supported."""
    cli, seen = _capture(type=click.Duration(), envvar="TTL", multiple=True)
    result = runner.invoke(cli, [], env={"TTL": "1h 30m"})
    assert result.exit_code == 0, result.output
    assert tuple(seen["value"]) == (td(hours=1), td(minutes=30))

    result = runner.invoke(cli, ["--timeout", "5s", "--timeout", "250ms"])
    assert result.exit_code == 0, result.output
    assert tuple(seen["value"]) == (td(seconds=5), td(milliseconds=250))


def test_prompt_conversion_and_reprompt(runner):
    """Req 1, 13: prompt input is converted; invalid input re-prompts."""
    cli, seen = _capture(type=click.Duration(), prompt=True)
    result = runner.invoke(cli, [], input="x\n2m\n")
    assert result.exit_code == 0, result.output
    assert "Error: 'x' is not a valid duration." in result.output
    assert seen["value"] == td(minutes=2)


# --- Existing behaviour unchanged -------------------------------------------


def test_int_and_float_types_unchanged(runner):
    """Compatibility: INT and FLOAT options behave as before."""
    seen = {}

    @click.command()
    @click.option("--count", type=int)
    @click.option("--ratio", type=float)
    def cli(count, ratio):
        seen["count"] = count
        seen["ratio"] = ratio

    result = runner.invoke(cli, ["--count", "90", "--ratio", "1.5"])
    assert result.exit_code == 0, result.output
    assert seen == {"count": 90, "ratio": 1.5}

    result = runner.invoke(cli, ["--count", "90s"])
    assert result.exit_code == 2
    assert "'90s' is not a valid integer." in result.output


def test_datetime_type_unchanged(runner):
    """Compatibility: DateTime parsing and metavar are unaffected."""
    seen = {}

    @click.command()
    @click.option("--when", type=click.DateTime(["%Y-%m-%d"]))
    def cli(when):
        seen["when"] = when

    result = runner.invoke(cli, ["--when", "2024-01-02"])
    assert result.exit_code == 0, result.output
    assert seen["when"] == datetime.datetime(2024, 1, 2)
    result = runner.invoke(cli, ["--help"])
    assert "[%Y-%m-%d]" in result.output
