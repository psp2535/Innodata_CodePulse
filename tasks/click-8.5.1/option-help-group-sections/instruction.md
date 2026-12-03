# Group options under custom help-page headings

**Background**

Commands with dozens of options (network settings, output formatting, authentication, ...) currently show one long `Options:` list on the help page, which is hard to scan. Users coming from `argparse` expect "argument groups". Today the only way to get them in Click is to override `Command.format_options` or install a third-party package such as `click-option-group`. This feature adds a small, opt-in way to list related options under their own help section. It only changes how help is displayed.

## Requirements

1. `click.Option` must accept a new keyword argument `help_group: str | None = None`. The value must be stored on the instance as `Option.help_group`, which is `None` by default. The argument must also work through the `@click.option(...)` decorator, which passes keyword arguments through to `Option`.
2. Passing an empty string (`help_group=""`) must raise `ValueError` with exactly this message: `'help_group' must be a non-empty string or None.`
3. Options whose `help_group` is `None` must stay in the existing `Options` section, and so must the automatic help option (for example `--help`). That section keeps its current heading (`Options:`), position and formatting.
4. Each distinct non-`None` `help_group` value must become its own help section. The heading is the group string, formatted like every other section heading: the text followed by a colon, with no indentation (for example `Network:`). Rows are indented the same way as in `Options:`. These sections must come right after the `Options` section and before the epilog. They are ordered by where each group first appears in the command's parameter order (`Command.get_params(ctx)`). Within a section, options keep their declaration order.
5. Each section, including `Options`, must be laid out on its own. The width of the left column comes only from the rows in that section, so one very long option name in one group does not change the padding in another section.
6. Hidden options (`hidden=True`, whose help record is `None`) must not be listed. A group with no visible option must not produce a section, not even an empty heading. If every user option is grouped, the `Options` section still lists the help option. The `Options` section is left out only when it would have no rows at all, for example when every option is grouped and `add_help_option=False`.
7. For a `click.Group`, the `Commands` section must still come after all option sections, including the group sections. The `Positional arguments` section is unchanged: same content, same layout, and it keeps its place before `Options`.
8. `help_group` only affects help output. Parsing, the values passed to the callback, error handling and all other option behaviour stay the same.
9. If no option uses `help_group` (or every option passes `help_group=None` explicitly), help output must be byte-for-byte identical to the current output, for both commands and groups.
10. When an option's `help_group` is set, `Option.to_info_dict()` (and therefore `Context.to_info_dict()`) must include a `"help_group"` key holding that value. When `help_group` is `None`, the key must be left out, so the info dict of an option that does not use the feature is exactly as before.

## Public API

- `click.Option(param_decls=None, ..., help_group: str | None = None, **attrs)`
- `@click.option(*param_decls, help_group=..., ...)`
- Attribute `Option.help_group: str | None`
- `Option.to_info_dict()["help_group"]`, present only when `help_group` is not `None`

## Examples

```python
import click

@click.command(epilog="See the docs for more.")
@click.option("--verbose", is_flag=True, help="Be loud.")
@click.option("--host", help="Server host.", help_group="Network")
@click.option("--port", type=int, help="Server port.", help_group="Network")
@click.option("--token", help="API token.", help_group="Auth")
def cli(verbose, host, port, token):
    pass
```

`cli --help` prints:

```
Usage: cli [OPTIONS]

Options:
  --verbose  Be loud.
  --help     Show this message and exit.

Network:
  --host TEXT     Server host.
  --port INTEGER  Server port.

Auth:
  --token TEXT  API token.

  See the docs for more.
```

The left column of each section is padded separately (`--verbose` and `--help` are aligned with each other, `--host TEXT` and `--port INTEGER` with each other). `Network` and `Auth` come after `Options`, in order of first appearance, and the epilog stays last.

```python
click.Option(["--x"], help_group="")
# ValueError: 'help_group' must be a non-empty string or None.

click.Option(["--x"], help_group="Network").to_info_dict()["help_group"]
# 'Network'

"help_group" in click.Option(["--x"]).to_info_dict()
# False
```

## Compatibility

`help_group` defaults to `None`. Commands and groups that don't use it must produce exactly the same help output and the same `to_info_dict()` data as before. No existing public signature changes, apart from the new optional keyword argument.


## Environment

- The `pallets/click` repository is checked out at `/app` (release `8.5.1`, commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`).
- Implement the feature in the library source under `src/click/`. Do not modify existing tests.
- The package is installed in editable mode; run the existing test-suite with `python -m pytest` from `/app`.
