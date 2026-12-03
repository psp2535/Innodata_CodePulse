# Opt-in unique-prefix resolution of subcommands

**Background.** Tools like `hg` and many internal CLIs let users type a unique abbreviation of a subcommand: `tool st` runs `tool status`. Click only documents this as a recipe that overrides `Group.get_command`. That recipe ignores hidden commands, gives no consistent error for ambiguous abbreviations, and reports the abbreviation instead of the real command name in `command_path`. Click should provide this behaviour as a built-in, opt-in switch on `Group`.

## Requirements

1. `click.Group` must accept a new keyword argument `allow_prefix_matching: bool = False` and store it as the public attribute `Group.allow_prefix_matching`. It must also be accepted wherever group keyword arguments are forwarded: `@click.group(...)`, `@some_group.group(...)` and `click.CommandCollection(...)`. The attribute is read each time a command is resolved, so setting it after construction takes effect. When it is `False` (the default), resolution behaves exactly as before and abbreviations are rejected with the existing `No such command` error.
2. When resolving a subcommand token, the existing exact lookup always runs first: `get_command` with the token, then `get_command` with the token normalized by the context's `token_normalize_func`, if one is set. If either finds a command, that command is used even when the token is also a prefix of other command names. For example, with commands `stat` and `status`, the token `stat` runs `stat`.
3. If there is no exact match and prefix matching is enabled, the candidates are the names returned by the group's `list_commands(ctx)` where:
   - the name, normalized with `token_normalize_func` (if set), starts with the normalized token, and
   - `get_command(ctx, name)` returns a command that is not hidden.

   An empty token is never treated as a prefix.
4. If there is exactly one candidate, that command is invoked. `Group.resolve_command(ctx, args)` must return a tuple `(full_name, command, remaining_args)`, where `full_name` is the candidate's name as listed by `list_commands`, not the abbreviation. Because of this:
   - the subcommand context's `info_name` is the full name;
   - its `command_path` is the full path (e.g. `tool status`);
   - the parent context's `invoked_subcommand` is the full name;
   - `default_map` lookups use the full name.
5. If there are two or more candidates, a `click.UsageError` must be raised with exactly this message:
   `Command '{typed}' is ambiguous. Possible matches: {names}.`
   - `{typed}` is the token exactly as given on the command line, before normalization.
   - `{names}` is the candidate names (as listed by `list_commands`), sorted and joined with `, `. The sort does not depend on the order `list_commands` returns them in.

   In standalone mode this prints as `Error: ...` and exits with code 2.
6. If there are no candidates, the existing `No such command` error is raised unchanged. The output is identical to what the group produces with prefix matching disabled.
7. A hidden command can only be invoked by its exact name. It never counts as a candidate, so it can neither be reached by a prefix nor make a prefix ambiguous.
8. In chain mode (`chain=True`), each chained subcommand token is resolved by the same rules. An ambiguous token anywhere in the chain produces the error from rule 5.
9. On a `CommandCollection`, the candidates come from its combined `list_commands`: its own commands plus all sources.
10. The setting applies only to the group it is set on. Nested groups are not affected by their parent's flag and use their own `allow_prefix_matching`, which defaults to `False`.
11. Shell completion is unaffected. Completing a partial subcommand name still offers the full visible names that start with it. While parsing for completion (resilient parsing), an ambiguous prefix must not raise an error; it is treated like an unknown command.

## Public API

- `click.Group(name=None, commands=None, invoke_without_command=False, no_args_is_help=None, subcommand_metavar=None, chain=False, result_callback=None, allow_prefix_matching=False, **kwargs)`
- `Group.allow_prefix_matching: bool`
- Also accepted through `click.group(...)`, `Group.group(...)` and `click.CommandCollection(...)`.

## Examples

```python
import click

@click.group(allow_prefix_matching=True)
def cli():
    pass

@cli.command()
@click.pass_context
def status(ctx):
    click.echo(f"status via {ctx.command_path}")

@cli.command()
def stash():
    click.echo("stash")

@cli.command()
def commit():
    click.echo("commit")
```

```
$ tool stat
status via tool status
$ tool co
commit
$ tool st
Usage: tool [OPTIONS] COMMAND [ARGS]...
Try 'tool --help' for help.

Error: Command 'st' is ambiguous. Possible matches: stash, status.
$ echo $?
2
```

Additional cases (all with `allow_prefix_matching=True`):

- Commands `stat` and `status`: `stat` runs `stat` (exact match), `statu` runs `status`, and `sta` fails with `Command 'sta' is ambiguous. Possible matches: stat, status.`
- Commands `status`, `stash`, `start` and `commit`: `st` fails with `Command 'st' is ambiguous. Possible matches: start, stash, status.`, even if `list_commands` returns the names in a different order.
- With `context_settings={"token_normalize_func": str.lower}` and commands `status` and `stash`, `ST` fails with `Command 'ST' is ambiguous. Possible matches: stash, status.`. With the same setting and a command registered as `Status`, `ST` runs `Status`, and its `info_name` is `Status`.
- A visible `deploy` and a hidden `debug`: `de` runs `deploy`. A hidden `secret`: `sec` gives `No such command`, and `secret` runs it.

## Compatibility

Without `allow_prefix_matching=True`, groups and command collections behave exactly as before: exact-name lookup, `token_normalize_func` fallback, hidden-command handling, chain mode, the `No such command` error, and shell completion are all unchanged. With the flag enabled, every command line that worked before still resolves to the same command, because exact matches always take precedence.


## Environment

- The `pallets/click` repository is checked out at `/app` (release `8.5.1`, commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`).
- Implement the feature in the library source under `src/click/`. Do not modify existing tests.
- The package is installed in editable mode; run the existing test-suite with `python -m pytest` from `/app`.
