No manual edits were made to any generated task package. Every file under `tasks/` is
pipeline output: specification, reference patch, hidden tests and test lists.

Changes made to the *pipeline* during development, after observing its behaviour, are
listed below for transparency:

1. **Novelty index, decorator parameters.** `@click.option(**attrs)` forwards to
   `Option.__init__`, but `option` is also a plain function. The index first answered
   "absent" for `option(deprecated=...)`. Decorator owners are now resolved to the target
   class before function lookup, and a regression test was added
   (`test_symbol_index_resolves_inheritance_and_decorators`).
2. **Mutation operator, string corruption.** Appending a suffix to message strings
   produced mutants that substring assertions could not detect (they survived on the
   hand-written fixture). The corruption is now inserted in the middle of the literal.
   Chained comparisons (`0 <= x <= 1`) are now mutated operator by operator.
3. **Selection weights.** Feature richness and difficulty now weigh more in the max-min
   selection (0.2 → 0.6). An easy testing-utility candidate was being preferred over richer
   interaction features only because it touched a different module.

Notes on the recorded sample run:

- The build time of `option-help-group-sections` (6,338 s) includes about 93 minutes
  during which the laptop was in Windows Modern Standby (System log: entered 12:06:56,
  resumed 13:41:43). The pipeline itself spent about 11 minutes on that task.
- The local validation runs on Windows 11 with Python 3.14.4; the task image is
  `python:3.14-slim` (Linux). The official Linux matrix comes from `python -m taskfactory harbor`
  or the CI workflow `.github/workflows/validate.yml`.
