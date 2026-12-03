# Read option values from files named by environment variables

**Background.** Containerised deployments, such as Docker secrets and Kubernetes secret volumes, usually pass secrets as *files* instead of plain environment variables. This keeps the values out of process listings and `docker inspect`. By convention, a variable such as `DB_PASSWORD_FILE=/run/secrets/db_password` holds the path of a file whose contents are the real value. Today, click users have to write a callback for every such option, and those callbacks often get precedence, prompting and `ctx.get_parameter_source()` reporting wrong. Click should support this convention for options as a built-in value source.

## Requirements

1. `click.Option` (and therefore `@click.option`) must accept a new keyword argument `file_envvar: str | Sequence[str] | None = None`. It must be stored unchanged on the instance as `Option.file_envvar`, for example `"T_FILE"` or `["A_FILE", "B_FILE"]`. The default is `None`, which turns the feature off.
2. **Variable lookup.** If `file_envvar` is a string, that environment variable is checked. If it is a sequence, the names are checked in order and the **first variable that is set and non-empty** is used. Later names are not checked. A variable set to the empty string must be treated exactly like an unset variable. The variable's value is the path of the file to read.
3. **Precedence.** An option's value is resolved in this order: command line > `envvar` (including the automatic `auto_envvar_prefix` variable) > `file_envvar` > `Context.default_map` > `default` > prompt. The file is read only when no higher-precedence source supplied a value. If a value comes from the command line or from `envvar`, the file is never opened, so a missing file causes no error. If a value comes from `file_envvar`, the option must **not** prompt, even with `prompt=True`. If no `file_envvar` variable is set, resolution falls through to `default_map`, `default` and the prompt as before.
4. **File contents.** The file is read as UTF-8 text, whatever the locale. For example, a file containing `pässwörd-密码` followed by a newline gives the value `pässwörd-密码`. Exactly one trailing line ending (`\n` or `\r\n`) is removed. Nothing else is stripped: surrounding spaces, further trailing newlines and inner `\r\n` sequences are kept. An empty file, or a file containing only one line ending, gives the empty string `""`.
5. **Conversion.** The resulting string must be handled exactly like a value read from an environment variable:
   - Options with `multiple=True` or `nargs != 1` split it with the type's `split_envvar_value`. That means whitespace for most types and `os.pathsep` for `click.Path`. When both `multiple` and `nargs` are used, the parts are grouped into tuples of `nargs`.
   - The value is then converted by the option's type as usual.
   - Flags interpret it the same way as an env var value, so `true` enables a `--debug/--no-debug` flag.
   - A value that fails conversion gives the usual error. For example, an `--port` option with `type=int` whose file contains `abc` exits with code 2 and reports `Invalid value for '--port'`.
6. **Read errors.** If the file cannot be read, a `click.BadParameter` must be raised. This covers any `OSError`, such as a missing file or a directory, and content that is not valid UTF-8. The message is `Could not read file '{path}' named by environment variable '{name}'.`, where `{path}` is the variable's value exactly as found in the environment and `{name}` is the variable name. In standalone mode it is shown with the usual prefix, for example `Error: Invalid value for '--password': Could not read file '/run/secrets/x' named by environment variable 'DB_PASSWORD_FILE'.`. The exit code is `2`, and the command callback does not run.
7. **Source reporting.** For a value obtained through `file_envvar`, `ctx.get_parameter_source(name)` must return `click.ParameterSource.ENVIRONMENT`. This applies even when the value is the empty string.
8. **Help.** When `show_envvar=True` and `file_envvar` is non-empty, the option's help text must include the extra item `file env var: NAME`. Multiple names are joined by `, `. The item goes inside the same bracket as the other extras, which are separated by `; `. It comes right after the `env var: ...` item, or first if there is none, and before the `default`, range and `required` items. Examples:
   - `[env var: DB_PASSWORD; file env var: DB_PASSWORD_FILE]`
   - `[env var: A; file env var: A_FILE, B_FILE; default: x]`
   - `[file env var: T_FILE]`
   - `[file env var: T_FILE; required]`
   - with `help="Secret."`: `Secret.  [file env var: T_FILE]`

   Without `show_envvar=True`, nothing about `file_envvar` appears in help.
9. **No automatic name.** `file_envvar` is never derived from `auto_envvar_prefix`. With `auto_envvar_prefix="APP"`, an option `--token` is **not** read from `APP_TOKEN_FILE` unless that name is listed explicitly in `file_envvar`. With `show_envvar=True`, its help extra stays exactly `[env var: APP_TOKEN]`, with no `file env var` item.
10. **Introspection.** When `file_envvar` is not `None`, `Option.to_info_dict()` (and therefore `Context.to_info_dict()`) must include the key `"file_envvar"` with the configured value. When `file_envvar` is `None`, the dictionary must **not** contain a `"file_envvar"` key, so it is identical to what it was before this feature.
11. **Compatibility.** Options that don't use `file_envvar` must behave exactly as before. That covers value resolution, help output such as `[env var: NAME]`, `to_info_dict()` output and error messages. For example, a `required=True` option with no value still fails with `Missing option '--token'`, even if an unrelated `*_FILE` variable is set.

## Public API

- `click.Option(param_decls, ..., file_envvar: str | Sequence[str] | None = None, ...)`
- `@click.option(..., file_envvar=...)`
- `Option.file_envvar` attribute
- `"file_envvar"` key in `Option.to_info_dict()`, present only when `file_envvar` is not `None`

## Examples

```python
import click

@click.command()
@click.option(
    "--password",
    envvar="DB_PASSWORD",
    file_envvar="DB_PASSWORD_FILE",
    show_envvar=True,
)
@click.pass_context
def cli(ctx, password):
    click.echo(password)
    click.echo(ctx.get_parameter_source("password").name)
```

```
$ printf 's3cret\n' > /run/secrets/db
$ DB_PASSWORD_FILE=/run/secrets/db cli
s3cret
ENVIRONMENT
$ DB_PASSWORD=plain DB_PASSWORD_FILE=/run/secrets/db cli
plain
ENVIRONMENT
$ DB_PASSWORD_FILE=/missing cli
Usage: cli [OPTIONS]
Try 'cli --help' for help.

Error: Invalid value for '--password': Could not read file '/missing' named by environment variable 'DB_PASSWORD_FILE'.
$ echo $?
2
$ cli --help
  ...
  --password TEXT  [env var: DB_PASSWORD; file env var: DB_PASSWORD_FILE]
```

```python
click.Option(["--t"], file_envvar="T_FILE").to_info_dict()["file_envvar"]  # "T_FILE"
"file_envvar" in click.Option(["--t"]).to_info_dict()                       # False
```

## Compatibility

The feature is opt-in. When `file_envvar` is not passed, nothing changes: no files are read, no new help text appears, `to_info_dict()` returns the same keys as before, and precedence, prompting and source reporting work exactly as they do today.


## Environment

- The `pallets/click` repository is checked out at `/app` (release `8.5.1`, commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`).
- Implement the feature in the library source under `src/click/`. Do not modify existing tests.
- The package is installed in editable mode; run the existing test-suite with `python -m pytest` from `/app`.
