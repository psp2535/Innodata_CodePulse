# Read option values from files named by environment variables

| Field | Value |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click.git) |
| Base commit | `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` (`8.5.1`) |
| Category | `value-sources` |
| Difficulty | medium |
| fail_to_pass tests | 38 |
| pass_to_pass tests | 2331 (calibrated on Linux) |
| Mutation score | 32/32 = 1.0 (6 equivalent mutants filtered) |
| Local validation | nop = 0.0, oracle = 1.0 |
| Repair rounds | 2 |

**Summary.** Add `Option(file_envvar=...)`, following the Docker/Kubernetes `*_FILE` secrets convention. If the named environment variable is set, the option's value is read from the file it points to. Its precedence sits between the regular envvar and default_map.

**Motivation.** Containerised deployments pass secrets as files (`DB_PASSWORD_FILE=/run/secrets/db`) rather than plain env vars, so they don't leak into process listings. Click users currently write a callback for each option. A built-in source keeps the precedence rules and source reporting correct.

**Behaviour rules exercised**
- `Option(..., file_envvar: str | Sequence[str] | None = None)`, stored as `Option.file_envvar`. With a sequence, the first variable that is set and non-empty is used.
- Precedence: command line > `envvar` (including auto envvar) > `file_envvar` > default_map > default > prompt. A set `file_envvar` stops the option from prompting.
- The file is read as UTF-8 text, and exactly one trailing `\n` or `\r\n` is removed. The resulting string is then treated as an envvar value: options with `multiple=True` or `nargs != 1` split it with `type.split_envvar_value`, and it is type-converted as usual.
- An empty env var value is treated as unset.
- If the file can't be read (`OSError`), raise `BadParameter` with `Could not read file '{path}' named by environment variable '{name}'.`, shown with the usual `Invalid value for '--opt'` prefix. Exit code 2.
- `ctx.get_parameter_source(name)` reports `ParameterSource.ENVIRONMENT` for a value read through `file_envvar`.
- With `show_envvar=True`, help adds `file env var: NAME` (multiple names joined with `, `) as an extra item after the `env var:` item, in the same bracket, separated by `; `.
- `file_envvar` is not derived from `auto_envvar_prefix`.
- `Option.to_info_dict()` includes `file_envvar`.

**Interactions with existing behaviour.** Interacts with Option.consume_value precedence, envvar splitting for multiple/nargs, ParameterSource reporting, prompting, default_map, show_envvar help extras and to_info_dict.

Validate with Harbor:

```bash
harbor run -p tasks/click-8.5.1/option-file-envvar-secrets -a nop -k 1 -o jobs/nop --no-delete -y      # expect 0.0
harbor run -p tasks/click-8.5.1/option-file-envvar-secrets -a oracle -k 1 -o jobs/oracle --no-delete -y # expect 1.0
```
