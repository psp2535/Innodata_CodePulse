# Opt-in unique-prefix resolution of subcommands

| Field | Value |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click.git) |
| Base commit | `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` (`8.5.1`) |
| Category | `command-dispatch` |
| Difficulty | easy |
| fail_to_pass tests | 25 |
| pass_to_pass tests | 2330 (calibrated on Linux) |
| Mutation score | 29/29 = 1.0 (4 equivalent mutants filtered) |
| Local validation | nop = 0.0, oracle = 1.0 |
| Repair rounds | 1 |

**Summary.** Add `Group(allow_prefix_matching=False)`. When enabled, a subcommand can be invoked by any prefix that identifies exactly one visible command (`st` -> `status`). An ambiguous prefix gives an error that lists the candidates.

**Motivation.** Tools like hg and many internal CLIs let users type unique abbreviations of subcommands. Click documents this only as a recipe that overrides `get_command`, and the recipe has no hidden-command handling or consistent error. A built-in switch makes it reliable.

**Behaviour rules exercised**
- `Group(..., allow_prefix_matching: bool = False)`, stored as `Group.allow_prefix_matching`. Default behaviour is unchanged.
- Resolution in `resolve_command` (after `token_normalize_func` is applied, as today): an exact match from `get_command` always wins.
- Otherwise, if enabled, candidates are the names from `list_commands(ctx)` that start with the (normalized) typed name and whose command is not hidden. Each candidate is normalized with `token_normalize_func` before comparison.
- Exactly one candidate: that command is used, and `resolve_command` returns its full canonical name, so `info_name`/`command_path` show the full name.
- Two or more candidates: raise `UsageError` with `Command '{typed}' is ambiguous. Possible matches: {names}.`, where `{names}` is the sorted candidate names joined with `, `. Exit code 2.
- No candidate: the existing `No such command` error is unchanged.
- Hidden commands can only be invoked by their exact name.
- Works in chain mode (each chained token is resolved the same way) and with `CommandCollection` (candidates come from its combined `list_commands`).
- The setting applies only to the group it is set on. Nested groups have their own flag.
- Shell completion is unaffected.

**Interactions with existing behaviour.** Interacts with token_normalize_func, hidden commands, chain mode, CommandCollection.list_commands, resolve_command's returned name and existing NoSuchCommand errors.

Validate with Harbor:

```bash
harbor run -p tasks/click-8.5.1/group-unique-prefix-matching -a nop -k 1 -o jobs/nop --no-delete -y      # expect 0.0
harbor run -p tasks/click-8.5.1/group-unique-prefix-matching -a oracle -k 1 -o jobs/oracle --no-delete -y # expect 1.0
```
