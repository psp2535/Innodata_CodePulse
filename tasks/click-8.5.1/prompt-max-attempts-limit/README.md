# Limit invalid prompt attempts with max_attempts

| Field | Value |
|---|---|
| Repository | [pallets/click](https://github.com/pallets/click.git) |
| Base commit | `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` (`8.5.1`) |
| Category | `terminal-ui` |
| Difficulty | easy |
| fail_to_pass tests | 22 |
| pass_to_pass tests | 2332 (calibrated on Linux) |
| Mutation score | 34/34 = 1.0 (7 equivalent mutants filtered) |
| Local validation | nop = 0.0, oracle = 1.0 |
| Repair rounds | 1 |

**Summary.** Add a `max_attempts` argument to `prompt()` and `confirm()`, and `prompt_max_attempts` to `Option`. After that many invalid answers the prompt gives up by raising `click.Abort` instead of looping forever.

**Motivation.** In semi-interactive scripts and CI jobs that pipe answers, a bad value makes `prompt` loop forever (or until EOF), which hides the real error. Users want 'three strikes and abort' behaviour, as in sudo or ssh password prompts.

**Behaviour rules exercised**
- `prompt(..., max_attempts: int | None = None)` and `confirm(..., max_attempts: int | None = None)`. `None` keeps the current unlimited behaviour. A value below 1 raises `ValueError("'max_attempts' must be at least 1.")`.
- For `prompt`, each of these counts as a failed attempt: a value that fails type conversion (`UsageError`), a confirmation-prompt mismatch, and empty input when there is no default.
- For `confirm`, each answer that is not a recognised yes/no (with no default applicable) counts as a failed attempt.
- The usual error message for the failed attempt is still printed (for example `Error: 'x' is not a valid integer.` or `Error: invalid input`). After the error for attempt number `max_attempts`, the function raises `click.Abort` instead of prompting again.
- Valid input at any attempt returns normally. Attempts are counted per call.
- `Option(..., prompt_max_attempts: int | None = None)` is stored on `Option.prompt_max_attempts` and passed as `max_attempts` when the option prompts (also for boolean flags that use `confirm`).
- In standalone mode the Abort shows `Aborted!` and exits with code 1, as with Ctrl-C.
- `Option.to_info_dict()` is unchanged (prompt settings aren't reported today).

**Interactions with existing behaviour.** Interacts with prompt type conversion errors, confirmation_prompt, defaults/empty input, confirm's yes/no parsing, Option.prompt_for_value for flags and values, and Abort handling in Command.main.

Validate with Harbor:

```bash
harbor run -p tasks/click-8.5.1/prompt-max-attempts-limit -a nop -k 1 -o jobs/nop --no-delete -y      # expect 0.0
harbor run -p tasks/click-8.5.1/prompt-max-attempts-limit -a oracle -k 1 -o jobs/oracle --no-delete -y # expect 1.0
```
