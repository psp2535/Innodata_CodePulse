import pytest

import click


def _run_prompt(runner, input, **kwargs):
    seen = {}

    @click.command()
    def cli():
        seen["value"] = click.prompt("Port", **kwargs)

    result = runner.invoke(cli, input=input)
    return result, seen


def _run_confirm(runner, input, **kwargs):
    seen = {}

    @click.command()
    def cli():
        seen["value"] = click.confirm("Continue?", **kwargs)

    result = runner.invoke(cli, input=input)
    return result, seen


# --- argument validation ----------------------------------------------------


@pytest.mark.parametrize("func", ["prompt", "confirm"])
@pytest.mark.parametrize("limit", [0, -1])
def test_max_attempts_below_one_raises_value_error(runner, func, limit):
    """Requirement 3: max_attempts below 1 raises ValueError before prompting."""

    @click.command()
    def cli():
        getattr(click, func)("Ask me", max_attempts=limit)

    result = runner.invoke(cli, input="y\n", standalone_mode=False)
    assert isinstance(result.exception, ValueError)
    assert str(result.exception) == "'max_attempts' must be at least 1."
    assert "Ask me" not in result.output


# --- prompt -----------------------------------------------------------------


def test_prompt_aborts_after_max_conversion_failures(runner):
    """Requirements 1, 4, 6, 9: conversion errors are counted, then Abort."""
    result, seen = _run_prompt(runner, "abc\nxyz\n5\n", type=int, max_attempts=2)
    assert result.exit_code == 1
    assert "Error: 'abc' is not a valid integer." in result.output
    assert "Error: 'xyz' is not a valid integer." in result.output
    assert "Aborted!" in result.output
    assert result.output.count("Port: ") == 2
    assert "value" not in seen


def test_prompt_limit_raises_abort_exception(runner):
    """Requirement 6: reaching the limit raises click.Abort."""

    @click.command()
    def cli():
        click.prompt("Port", type=int, max_attempts=1)

    result = runner.invoke(cli, input="abc\n5\n", standalone_mode=False)
    assert isinstance(result.exception, click.Abort)
    assert "Error: 'abc' is not a valid integer." in result.output


def test_prompt_empty_input_without_default_counts(runner):
    """Requirement 4: empty input without a default is a failed attempt."""
    result, seen = _run_prompt(runner, "\n\n\n5\n", type=int, max_attempts=3)
    assert result.exit_code == 1
    assert "Aborted!" in result.output
    assert result.output.count("Port: ") == 3
    assert "value" not in seen

    result, seen = _run_prompt(runner, "\n\n\n5\n", type=int, max_attempts=4)
    assert result.exit_code == 0, result.output
    assert seen["value"] == 5


def test_prompt_empty_input_with_default_is_not_a_failure(runner):
    """Requirement 4: empty input uses the default and is not counted."""
    result, seen = _run_prompt(runner, "\n", default=5, type=int, max_attempts=1)
    assert result.exit_code == 0, result.output
    assert seen["value"] == 5


def test_prompt_confirmation_mismatch_counts(runner):
    """Requirements 4, 6: a confirmation mismatch is a failed attempt."""
    result, seen = _run_prompt(
        runner, "a\nb\nc\nd\ne\ne\n", confirmation_prompt=True, max_attempts=2
    )
    assert result.exit_code == 1
    assert result.output.count("Error: The two entered values do not match.") == 2
    assert "Aborted!" in result.output
    assert "value" not in seen


def test_prompt_failure_kinds_share_one_counter(runner):
    """Requirement 4: conversion errors and mismatches add to the same count."""
    result, seen = _run_prompt(
        runner,
        "abc\n1\n2\n3\n3\n",
        type=int,
        confirmation_prompt=True,
        max_attempts=2,
    )
    assert result.exit_code == 1
    assert "Error: 'abc' is not a valid integer." in result.output
    assert "Error: The two entered values do not match." in result.output
    assert "Aborted!" in result.output
    assert "value" not in seen


def test_prompt_valid_value_on_last_attempt(runner):
    """Requirement 7: a valid value on the last allowed attempt is returned."""
    result, seen = _run_prompt(runner, "abc\nxyz\n7\n", type=int, max_attempts=3)
    assert result.exit_code == 0, result.output
    assert seen["value"] == 7
    assert "Aborted!" not in result.output


def test_attempts_are_counted_per_call(runner):
    """Requirement 7: each call starts counting from zero."""
    seen = []

    @click.command()
    def cli():
        seen.append(click.prompt("First", type=int, max_attempts=2))
        seen.append(click.prompt("Second", type=int, max_attempts=2))
        seen.append(click.confirm("Third?", max_attempts=2))

    result = runner.invoke(cli, input="abc\n1\nxyz\n2\nmaybe\ny\n")
    assert result.exit_code == 0, result.output
    assert seen == [1, 2, True]


@pytest.mark.parametrize("kwargs", [{}, {"max_attempts": None}])
def test_prompt_unlimited_by_default(runner, kwargs):
    """Requirements 1, 11: without a limit, prompt keeps asking."""
    result, seen = _run_prompt(runner, "a\nb\nc\nd\n5\n", type=int, **kwargs)
    assert result.exit_code == 0, result.output
    assert seen["value"] == 5
    assert result.output.count("is not a valid integer.") == 4


# --- confirm ----------------------------------------------------------------


def test_confirm_aborts_after_max_invalid_answers(runner):
    """Requirements 2, 5, 6, 9: invalid confirm answers are counted."""
    result, seen = _run_confirm(runner, "maybe\nhmm\ny\n", max_attempts=2)
    assert result.exit_code == 1
    assert result.output.count("Error: invalid input") == 2
    assert result.output.count("Continue? [y/N]: ") == 2
    assert "Aborted!" in result.output
    assert "value" not in seen


def test_confirm_empty_input_without_default_counts(runner):
    """Requirement 5: empty input with default=None is a failed attempt."""
    result, seen = _run_confirm(runner, "\n\ny\n", default=None, max_attempts=2)
    assert result.exit_code == 1
    assert result.output.count("Error: invalid input") == 2
    assert "Aborted!" in result.output
    assert "value" not in seen


def test_confirm_default_applies_without_failure(runner):
    """Requirements 5, 7: empty input with a default returns the default."""
    result, seen = _run_confirm(runner, "\n", default=True, max_attempts=1)
    assert result.exit_code == 0, result.output
    assert seen["value"] is True

    result, seen = _run_confirm(runner, "nope\nn\n", max_attempts=2)
    assert result.exit_code == 0, result.output
    assert seen["value"] is False


@pytest.mark.parametrize("kwargs", [{}, {"max_attempts": None}])
def test_confirm_unlimited_by_default(runner, kwargs):
    """Requirements 2, 11: without a limit, confirm keeps asking."""
    result, seen = _run_confirm(runner, "a\nb\nc\nd\ny\n", **kwargs)
    assert result.exit_code == 0, result.output
    assert seen["value"] is True
    assert result.output.count("Error: invalid input") == 4


# --- Option -----------------------------------------------------------------


def test_option_prompt_max_attempts_attribute():
    """Requirement 8: Option stores prompt_max_attempts, defaulting to None."""
    assert click.Option(["--n"], prompt=True).prompt_max_attempts is None
    opt = click.Option(["--n"], prompt=True, prompt_max_attempts=3)
    assert opt.prompt_max_attempts == 3


def test_option_prompt_max_attempts_aborts_command(runner):
    """Requirements 8, 9: an option prompt aborts the command after the limit."""
    called = []

    @click.command()
    @click.option("--port", type=int, prompt=True, prompt_max_attempts=2)
    def cli(port):
        called.append(port)

    result = runner.invoke(cli, input="abc\nxyz\n5\n")
    assert result.exit_code == 1
    assert result.output.count("is not a valid integer.") == 2
    assert "Aborted!" in result.output
    assert called == []

    result = runner.invoke(cli, input="abc\n5\n")
    assert result.exit_code == 0, result.output
    assert called == [5]


def test_option_callback_bad_parameter_counts(runner):
    """Requirements 4, 8: BadParameter from an option callback is counted."""

    def even(ctx, param, value):
        if value is not None and value % 2:
            raise click.BadParameter("must be even")
        return value

    called = []

    @click.command()
    @click.option("--n", type=int, prompt=True, callback=even, prompt_max_attempts=2)
    def cli(n):
        called.append(n)

    result = runner.invoke(cli, input="1\n3\n4\n")
    assert result.exit_code == 1
    assert result.output.count("Error: must be even") == 2
    assert "Aborted!" in result.output
    assert called == []


def test_bool_flag_prompt_max_attempts_uses_confirm(runner):
    """Requirement 8: boolean flag prompts also respect the limit."""
    called = []

    @click.command()
    @click.option("--yes/--no", "flag", prompt="Continue?", prompt_max_attempts=2)
    def cli(flag):
        called.append(flag)

    result = runner.invoke(cli, input="maybe\nhmm\ny\n")
    assert result.exit_code == 1
    assert result.output.count("Error: invalid input") == 2
    assert "Aborted!" in result.output
    assert called == []

    result = runner.invoke(cli, input="maybe\ny\n")
    assert result.exit_code == 0, result.output
    assert called == [True]


def test_option_to_info_dict_unchanged():
    """Requirement 10: to_info_dict does not report prompt_max_attempts."""
    limited = click.Option(["--n"], prompt=True, prompt_max_attempts=3)
    plain = click.Option(["--n"], prompt=True)
    info = limited.to_info_dict()
    assert "prompt_max_attempts" not in info
    assert "max_attempts" not in info
    assert info == plain.to_info_dict()


def test_option_without_limit_keeps_prompting(runner):
    """Requirement 11: options without prompt_max_attempts prompt until valid."""
    called = []

    @click.command()
    @click.option("--port", type=int, prompt=True)
    def cli(port):
        called.append(port)

    result = runner.invoke(cli, input="a\nb\nc\nd\n5\n")
    assert result.exit_code == 0, result.output
    assert called == [5]
    assert "Aborted!" not in result.output
