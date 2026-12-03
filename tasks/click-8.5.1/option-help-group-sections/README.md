# Group options under custom help-page headings

| Field | Value |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click.git) |
| Base commit | `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` (`8.5.1`) |
| Category | `help-output` |
| Difficulty | easy |
| fail_to_pass tests | 18 |
| pass_to_pass tests | 2331 (calibrated on Linux) |
| Mutation score | 25/25 = 1.0 (4 equivalent mutants filtered) |
| Local validation | nop = 0.0, oracle = 1.0 |
| Repair rounds | 2 |

**Summary.** Add a `help_group` argument to `Option`. Options with the same `help_group` value are listed under their own help section with that heading, instead of the single `Options` section.

**Motivation.** Commands with dozens of options (network, output, auth...) produce one long, hard-to-scan Options list. Users ask for argparse-style argument groups. Today they need to override `format_options` or install click-option-group. This is a small opt-in presentation feature.

**Behaviour rules exercised**
- `Option(..., help_group: str | None = None)`, stored as `Option.help_group`. An empty string raises `ValueError("'help_group' must be a non-empty string or None.")`.
- Options with `help_group=None` (and the automatic help option) stay in the existing `Options` section, which keeps its current position and formatting.
- Every distinct non-None `help_group` becomes a section whose heading is the group string. These sections are written right after the `Options` section, in order of each group's first appearance in `get_params(ctx)` order. Within a section, options keep declaration order.
- Each section is formatted with its own `formatter.write_dl` call, so column widths are computed per section.
- Hidden options (whose help record is None) are skipped. A group with no visible option produces no section. If every visible option is grouped, the `Options` section still holds the help option, and it is omitted only if it would be empty.
- For `Group`, the `Commands` section still comes after all option sections. The `Positional arguments` section is unchanged.
- With no `help_group` used anywhere, help output is byte-for-byte unchanged.
- `Option.to_info_dict()` includes `help_group`.

**Interactions with existing behaviour.** Interacts with Command.format_options, Group.format_commands ordering, hidden options, the automatic help option, the Positional arguments section and to_info_dict.

Validate with Harbor:

```bash
harbor run -p tasks/click-8.5.1/option-help-group-sections -a nop -k 1 -o jobs/nop --no-delete -y      # expect 0.0
harbor run -p tasks/click-8.5.1/option-help-group-sections -a oracle -k 1 -o jobs/oracle --no-delete -y # expect 1.0
```
