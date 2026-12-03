# Add a Duration parameter type returning datetime.timedelta

| Field | Value |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click.git) |
| Base commit | `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` (`8.5.1`) |
| Category | `param-type` |
| Difficulty | medium |
| fail_to_pass tests | 58 |
| pass_to_pass tests | 2331 (calibrated on Linux) |
| Mutation score | 38/40 = 0.95 (0 equivalent mutants filtered) |
| Local validation | nop = 0.0, oracle = 1.0 |
| Repair rounds | 1 |

**Summary.** Add `click.Duration(default_unit="s", min=None, max=None)`, which parses compact duration strings like `1h30m`, `250ms` or `1.5d` into `datetime.timedelta`. It supports a configurable unit for bare numbers and inclusive bounds.

**Motivation.** Timeouts, retry intervals and cache TTLs are common CLI inputs. Users write `--timeout 90s` or `--ttl 1h30m`, but click only offers INT/FLOAT, which leaves the unit ambiguous. A standard type removes boilerplate and gives consistent errors.

**Behaviour rules exercised**
- Constructor: `Duration(default_unit: str = "s", min: timedelta | None = None, max: timedelta | None = None)`. `default_unit` must be one of `ms`, `s`, `m`, `h`, `d`, `w`, otherwise raise `ValueError`.
- A `datetime.timedelta` value passes through unchanged, after the bounds check.
- A string is stripped of surrounding whitespace. It must then be a non-empty sequence of components `<number><unit>` with no spaces in between. `<number>` is digits with an optional fractional part. Units (case-sensitive) are `ms` = milliseconds, `s` = seconds, `m` = minutes, `h` = hours, `d` = days, `w` = weeks.
- A string that is a single bare number with no unit uses `default_unit` (for example `90` with the default means 90 seconds). A bare number mixed with other components (like `1h30`) is invalid.
- Each unit may appear at most once, in any order. A repeated unit fails with `'{value}' is not a valid duration: unit '{unit}' is repeated.`
- Any other malformed input, including an empty string, negative sign or unknown unit, fails with `'{value}' is not a valid duration.`
- Bounds are inclusive. Failures read `{value} is shorter than the minimum duration of {min}.` and `{value} is longer than the maximum duration of {max}.`, where `{min}`/`{max}` use `str(timedelta)`.
- `name` is `"duration"`, `get_metavar` returns `"DURATION"`, and `to_info_dict()` includes `default_unit`, `min` and `max` (bounds as total seconds floats or None).

**Interactions with existing behaviour.** Interacts with defaults (timedelta passthrough), envvars, multiple=True, prompt conversion, usage-error formatting and help metavars.

Validate with Harbor:

```bash
harbor run -p tasks/click-8.5.1/duration-parameter-type-timedelta -a nop -k 1 -o jobs/nop --no-delete -y      # expect 0.0
harbor run -p tasks/click-8.5.1/duration-parameter-type-timedelta -a oracle -k 1 -o jobs/oracle --no-delete -y # expect 1.0
```
