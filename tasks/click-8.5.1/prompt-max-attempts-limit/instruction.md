# Limit invalid prompt attempts with `max_attempts`

**Background**

When `click.prompt()` or `click.confirm()` gets an invalid answer, it prints an error and asks again. There is no limit on how often this happens. In semi-interactive scripts and CI jobs that pipe answers in, one bad value can make the prompt loop until input runs out, which hides the real problem. Users want a "three strikes and abort" rule like the password prompts in `sudo` or `ssh`: after a set number of invalid answers, the prompt gives up and the command aborts.

## Requirements

1. `click.prompt()` must accept a new keyword argument `max_attempts: int | None = None`. `None` keeps the current behaviour: it keeps prompting until a valid value is given.
2. `click.confirm()` must accept a new keyword argument `max_attempts: int | None = None` with the same meaning.
3. If `max_attempts` is not `None` and is less than 1, `prompt()` and `confirm()` must raise `ValueError` with the exact message `'max_attempts' must be at least 1.`. This check must happen before anything is prompted or read.
4. For `prompt()`, each of the following counts as one failed attempt:
   - a value whose conversion raises `click.UsageError`, including `click.BadParameter`. This covers type conversion errors such as `type=int`, and also errors raised by an option's callback while it prompts. The error prints as `Error: <message>`. For example, a callback that raises `click.BadParameter("must be even")` prints `Error: must be even`.
   - a confirmation value that does not match the first value (when `confirmation_prompt` is used);
   - empty input when there is no default. If there is a default, empty input uses the default and is not a failure.

   All failure kinds add to one shared counter within a single call.
5. For `confirm()`, each answer that is not a recognised yes/no answer counts as one failed attempt. Empty input counts as a failure only when `default` is `None`. If a default applies, empty input returns the default and is not a failure.
6. Each failed attempt still prints its usual error message, for example `Error: 'abc' is not a valid integer.`, `Error: The two entered values do not match.` or `Error: invalid input`. Empty input to `prompt()` still prints nothing, as today. After the failure for attempt number `max_attempts`, the function must raise `click.Abort` and must not prompt again. With `max_attempts=2`, the prompt is shown exactly twice before aborting.
7. A valid answer on any attempt returns normally, including on the last allowed attempt. Attempts are counted per call: each new call to `prompt()` or `confirm()` starts again from zero. So two separate prompts with `max_attempts=2` can each take one invalid answer and still succeed.
8. `click.Option` (and so `@click.option`) must accept a new keyword argument `prompt_max_attempts: int | None = None`. The value must be stored on the `Option.prompt_max_attempts` attribute, which is `None` by default. When the option prompts for its value, this setting must be used as `max_attempts`. This applies to value prompts, which use `prompt()`, and to boolean flags, which prompt through `confirm()`.
9. When the limit is reached while a command runs in standalone mode, the abort is handled like Ctrl-C: `Aborted!` is shown and the process exits with code 1. The command callback is not invoked.
10. `Option.to_info_dict()` must not change. It must not report `prompt_max_attempts`. An option created with `prompt_max_attempts` must produce the same info dict as the same option created without it.
11. When `max_attempts` / `prompt_max_attempts` is not given or is `None`, behaviour must be exactly as before: prompts repeat for as long as answers are invalid, with unchanged error messages.

## Public API

- `click.prompt(text, default=None, hide_input=False, confirmation_prompt=False, type=None, value_proc=None, prompt_suffix=": ", show_default=True, err=False, show_choices=True, max_attempts=None)`
- `click.confirm(text, default=False, abort=False, prompt_suffix=": ", show_default=True, err=False, max_attempts=None)`
- `click.Option(..., prompt_max_attempts=None)`, also accepted by `@click.option(...)`
- `Option.prompt_max_attempts: int | None`

## Examples

```python
import click

@click.command()
@click.option("--port", type=int, prompt=True, prompt_max_attempts=3)
def serve(port):
    click.echo(f"Serving on {port}")
```

Piping in `abc`, `xyz`, `???` gives:

```
Port: abc
Error: 'abc' is not a valid integer.
Port: xyz
Error: 'xyz' is not a valid integer.
Port: ???
Error: '???' is not a valid integer.
Aborted!
```

The exit code is 1. Piping in `abc` and then `8080` prints `Serving on 8080` and exits with code 0.

For `confirm`, a call of `click.confirm("Continue?", max_attempts=2)` inside a command, with the answers `maybe` and `hmm`, gives:

```
Continue? [y/N]: maybe
Error: invalid input
Continue? [y/N]: hmm
Error: invalid input
Aborted!
```

An invalid limit is rejected before anything is prompted:

```python
click.prompt("Port", max_attempts=0)
# ValueError: 'max_attempts' must be at least 1.
```

## Compatibility

When `max_attempts` / `prompt_max_attempts` is not given or is `None`, nothing changes. Prompts repeat for as long as the answers are invalid, error messages stay the same, and `Option.to_info_dict()` returns the same keys and values.


## Environment

- The `pallets/click` repository is checked out at `/app` (release `8.5.1`, commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`).
- Implement the feature in the library source under `src/click/`. Do not modify existing tests.
- The package is installed in editable mode; run the existing test-suite with `python -m pytest` from `/app`.
