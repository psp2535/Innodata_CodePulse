# Add a `Duration` parameter type returning `datetime.timedelta`

**Background**

Timeouts, retry intervals and cache TTLs are common CLI inputs. Users naturally write `--timeout 90s` or `--ttl 1h30m`, but click only offers `INT`/`FLOAT`. With those, the unit is unclear, and every project has to write its own parsing callback. Click should ship a standard parameter type that parses compact duration strings into `datetime.timedelta`. It should have a configurable unit for bare numbers, optional inclusive bounds, and consistent error messages.

## Requirements

1. A new parameter type class `Duration` must be added to `click.types` and exported at top level as `click.Duration` (the same object as `click.types.Duration`). It is a `click.ParamType` subclass. It must work when `convert(value, None, None)` is called without a parameter or context (as happens for prompts).

2. Constructor: `Duration(default_unit: str = "s", min: datetime.timedelta | None = None, max: datetime.timedelta | None = None)`. `default_unit` must be one of `ms`, `s`, `m`, `h`, `d`, `w` (case-sensitive). Any other value must raise `ValueError` at construction time.

3. A value that is already a `datetime.timedelta` must be returned unchanged (equal value, still a `timedelta`), after the bounds check of requirement 9.

4. A string value is first stripped of surrounding whitespace. It must then be a non-empty sequence of `<number><unit>` components with nothing between them (no spaces, no separators).
   - `<number>` is one or more ASCII digits, optionally followed by `.` and one or more ASCII digits. So `1.5` is valid, but `.5` and `1.` are not.
   - Units are case-sensitive: `ms` = milliseconds, `s` = seconds, `m` = minutes, `h` = hours, `d` = days, `w` = weeks.
   - Components may appear in any order. The result is the sum of all components as a `datetime.timedelta`. For example, `1h30m` → 90 minutes, `250ms` → 0.25 seconds, `1.5d` → 36 hours, `30m1h` → 90 minutes.

5. A string that is a single bare number with no unit uses `default_unit`. For example, `90` with the default unit means 90 seconds, and `250` with `default_unit="ms"` means 250 milliseconds. A bare number combined with other components (like `1h30`) is invalid (requirement 8).

6. Any other non-`timedelta` value (for example an `int` or `float` used as a `default`) must be converted with `str()` and then parsed as in requirements 4–5. So `default=90` means 90 of `default_unit`.

7. Each unit may appear at most once. If the string is otherwise well-formed but repeats a unit, conversion must fail with `'{value}' is not a valid duration: unit '{unit}' is repeated.`. For example: `'1h2h' is not a valid duration: unit 'h' is repeated.` A string that is malformed in any other way gets the message of requirement 8 instead, even if it also repeats a unit.

8. Any other malformed input must fail with `'{value}' is not a valid duration.`. This includes:
   - an empty (or whitespace-only) string
   - a negative sign
   - an unknown or wrongly-cased unit (`1x`, `1H`)
   - embedded spaces (`1h 30m`)
   - a bare number mixed with components
   - a value too large to represent as a `timedelta`

   Here `{value}` is the stripped input string rendered as a Python string literal, e.g. `'1x' is not a valid duration.` and `'' is not a valid duration.`

9. Bounds are inclusive and apply to both parsed strings and `timedelta` values.
   - A result below `min` fails with `{value} is shorter than the minimum duration of {min}.`
   - A result above `max` fails with `{value} is longer than the maximum duration of {max}.`
   - Both `{value}` (the converted duration) and `{min}`/`{max}` use `str(timedelta)`.

   For example, with `min=timedelta(seconds=10)` and `max=timedelta(minutes=1)`:
   - `5s` (or `timedelta(seconds=5)`) fails with `0:00:05 is shorter than the minimum duration of 0:00:10.`
   - `2m` (or `timedelta(minutes=2)`) fails with `0:02:00 is longer than the maximum duration of 0:01:00.`
   - `10s` and `1m` are accepted.

10. All failures use the normal parameter-type failure mechanism (raising `click.BadParameter`). On the command line they therefore produce a usage error with exit code 2, e.g. `Invalid value for '--timeout': '1x' is not a valid duration.`

11. The type's `name` is `"duration"` and its metavar is `"DURATION"`, so help shows e.g. `--timeout DURATION`.

12. `to_info_dict()` must return the standard keys (`param_type` is `"Duration"`, `name` is `"duration"`) plus `default_unit` (the string), `min` and `max`. Bounds are reported as total seconds as a `float` (`timedelta.total_seconds()`), or `None` when unset.

13. The type must integrate with existing features:
    - string and `timedelta` defaults
    - environment variables (`envvar=`)
    - `multiple=True`, including whitespace-split environment variable values
    - prompts: an invalid prompt answer shows the error and re-prompts. For example, answering `x` prints `Error: 'x' is not a valid duration.` and asks again.

## Public API

- `click.Duration(default_unit="s", min=None, max=None)`, also available as `click.types.Duration`.
- Instance attributes `default_unit`, `min`, `max`; `name = "duration"`; `get_metavar()` returns `"DURATION"`.

## Examples

```python
import datetime
import click

@click.command()
@click.option("--timeout", type=click.Duration(max=datetime.timedelta(hours=2)),
              default="30s")
def cli(timeout):
    click.echo(timeout.total_seconds())
```

```
$ cli --timeout 1h30m
5400.0
$ cli --timeout 90
90.0
$ cli --timeout 3h
Error: Invalid value for '--timeout': 3:00:00 is longer than the maximum duration of 2:00:00.
(exit code 2)
$ cli --timeout 1h1h
Error: Invalid value for '--timeout': '1h1h' is not a valid duration: unit 'h' is repeated.
```

```python
>>> click.Duration(default_unit="ms").convert("250", None, None)
datetime.timedelta(microseconds=250000)
>>> click.Duration(default_unit="sec")
ValueError: ...
```

## Compatibility

This change only adds new behaviour. Existing types (`INT`, `FLOAT`, `DateTime`, etc.), type inference from defaults, and all existing commands behave exactly as before when `Duration` is not used. For example, an `int` option given `90s` still fails with `'90s' is not a valid integer.`, and `DateTime` parsing and metavars are unchanged.


## Environment

- The `pallets/click` repository is checked out at `/app` (release `8.5.1`, commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`).
- Implement the feature in the library source under `src/click/`. Do not modify existing tests.
- The package is installed in editable mode; run the existing test-suite with `python -m pytest` from `/app`.
