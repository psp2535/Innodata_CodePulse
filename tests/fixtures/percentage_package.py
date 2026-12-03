"""A small hand-written task package used to self-test the validation gates without
any LLM call (it is NOT one of the generated tasks)."""

CANDIDATE = {
    "slug": "fixture-percentage-type",
    "title": "Percentage parameter type",
    "category": "param-type",
    "summary": "Add click.Percentage, a type that accepts '50%' or '0.5' and returns a float in [0, 1].",
    "motivation": "Self-test fixture.",
    "behaviour_rules": ["'N%' is divided by 100", "plain numbers are fractions", "range is [0, 1]"],
    "public_api": ["click.Percentage()"],
    "new_symbols": [{"kind": "top_level", "owner": "click", "name": "Percentage"}],
    "touched_files": ["src/click/types.py", "src/click/__init__.py"],
    "interactions": "default values, envvars",
    "difficulty": "easy",
}

INSTRUCTION = """# Add a `click.Percentage` parameter type

## Background
Command line tools often accept ratios such as a sampling rate. Users naturally type
either `25%` or `0.25`. Click has no type that accepts both spellings.

## Requirements
1. A new parameter type class `Percentage` must be exported as `click.Percentage`. It is
   used as `type=click.Percentage()` and takes no constructor arguments.
2. A value ending in `%` (surrounding whitespace is ignored) is parsed as a number and
   divided by 100, so `25%` converts to the float `0.25` and `100%` to `1.0`.
3. A value without `%` is parsed as a plain float fraction, so `0.5` converts to `0.5`.
4. The converted value must be within the closed range 0 to 1. Otherwise conversion fails
   with the message `{value!r} is not between 0% and 100%.` where `{value!r}` is the repr
   of the original user input, for example `'150%' is not between 0% and 100%.`.
5. Input that is not a number fails with the message `{value!r} is not a valid percentage.`,
   for example `'abc' is not a valid percentage.`.
6. A value that already is a `float` or `int` (for example a Python default) is treated as
   a fraction and range checked the same way.
7. The type's `name` is `percentage`, and `repr(click.Percentage())` is `Percentage`.

## Public API
- `click.Percentage` (class, subclass of `click.ParamType`).

## Examples
```python
@click.command()
@click.option("--rate", type=click.Percentage(), default="10%")
def cli(rate):
    click.echo(rate)
```
`cli --rate 25%` prints `0.25`; `cli --rate 2` exits with code 2 and reports
`'2' is not between 0% and 100%.`.

## Compatibility
No existing type changes behaviour.
"""

TYPES_SEARCH = '''    def __repr__(self) -> str:
        return "UUID"
'''

TYPES_REPLACE = '''    def __repr__(self) -> str:
        return "UUID"


class Percentage(ParamType[float]):
    """A ratio given either as a percentage (``"25%"``) or as a fraction
    (``"0.25"``). The converted value is a float between 0 and 1.

    .. versionadded:: 8.6
    """

    name = "percentage"

    def convert(
        self, value: t.Any, param: Parameter | None, ctx: Context | None
    ) -> float:
        original = value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            result = float(value)
        else:
            text = str(value).strip()
            divisor = 1.0
            if text.endswith("%"):
                text = text[:-1].strip()
                divisor = 100.0
            try:
                result = float(text) / divisor
            except ValueError:
                self.fail(
                    _("{value!r} is not a valid percentage.").format(value=original),
                    param,
                    ctx,
                )
        if not 0.0 <= result <= 1.0:
            self.fail(
                _("{value!r} is not between 0% and 100%.").format(value=original),
                param,
                ctx,
            )
        return result

    def __repr__(self) -> str:
        return "Percentage"
'''

TESTS = '''import pytest

import click
from click.testing import CliRunner


def make_cli():
    @click.command()
    @click.option("--rate", type=click.Percentage(), default="10%")
    def cli(rate):
        click.echo(repr(rate))

    return cli


# --- conversion ---------------------------------------------------------------
@pytest.mark.parametrize(("raw", "expected"), [("25%", 0.25), (" 100% ", 1.0), ("0%", 0.0)])
def test_percent_suffix(raw, expected):
    """Requirement 2: N% is divided by 100."""
    result = CliRunner().invoke(make_cli(), ["--rate", raw])
    assert result.exit_code == 0, result.output
    assert result.output == f"{expected!r}\\n"


def test_plain_fraction():
    """Requirement 3: values without % are fractions."""
    result = CliRunner().invoke(make_cli(), ["--rate", "0.5"])
    assert result.output == "0.5\\n"


def test_default_string_is_converted():
    """Requirement 2: defaults go through conversion."""
    result = CliRunner().invoke(make_cli(), [])
    assert result.output == "0.1\\n"


# --- errors -------------------------------------------------------------------
def test_out_of_range():
    """Requirement 4: range error message."""
    result = CliRunner().invoke(make_cli(), ["--rate", "150%"])
    assert result.exit_code == 2
    assert "'150%' is not between 0% and 100%." in result.output


def test_fraction_out_of_range():
    """Requirement 4: fractions above 1 are rejected."""
    result = CliRunner().invoke(make_cli(), ["--rate", "2"])
    assert result.exit_code == 2
    assert "'2' is not between 0% and 100%." in result.output


def test_not_a_number():
    """Requirement 5: invalid input message."""
    result = CliRunner().invoke(make_cli(), ["--rate", "abc"])
    assert result.exit_code == 2
    assert "'abc' is not a valid percentage." in result.output


# --- python values and metadata -------------------------------------------------
def test_python_numbers_are_fractions():
    """Requirement 6: numeric values are range checked fractions."""
    assert click.Percentage().convert(0.75, None, None) == 0.75
    with pytest.raises(click.BadParameter):
        click.Percentage().convert(3, None, None)


def test_name_and_repr():
    """Requirement 7: name and repr."""
    assert click.Percentage.name == "percentage"
    assert repr(click.Percentage()) == "Percentage"
'''

PACKAGE = {
    "instruction_md": INSTRUCTION,
    "edits": [
        {"path": "src/click/types.py", "search": TYPES_SEARCH, "replace": TYPES_REPLACE},
        {"path": "src/click/__init__.py",
         "search": "from .types import ParamType as ParamType\n",
         "replace": "from .types import ParamType as ParamType\nfrom .types import Percentage as Percentage\n"},
    ],
    "new_files": [],
    "test_file": {"name": "test_fixture_percentage_type.py", "content": TESTS},
    "requirement_trace": [],
    "notes": "fixture",
}
