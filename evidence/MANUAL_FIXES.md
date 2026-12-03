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

Platform calibration (after the first CI run on Linux):

4. **Windows-generated test lists on Linux.** The first CI run failed `verify` on Linux. Every
   task listed 27 `pass_to_pass` ids that exist only on Windows: 24 Windows-only tests that
   Linux skips, and 3 `test_detect_program_name` ids whose parametrize values embed `\` paths.
   One `fail_to_pass` id in `option-file-envvar-secrets` embeds `os.pathsep` (`x;y` on Windows,
   `x:y` on Linux). `python -m taskfactory calibrate` ran on Linux in CI, and its result
   (`evidence/linux_calibration.json`) was applied with `calibrate --from`. That removes the 27
   ids and renames the one feature id. No test, specification or solution was changed. To
   prevent a repeat, the synthesis prompt now forbids platform values in
   `@pytest.mark.parametrize` arguments, and the validator records any that slip through as
   a warning. A hard gate was tried and dropped: one accepted task contains such a value,
   so a hard gate would request an unrecorded repair and break the offline replay of the
   recorded run. Calibration on the evaluation platform handles these ids.
5. **Reproducible build date.** `task.toml` records a `created` date. The packager honours
   `SOURCE_DATE_EPOCH`, the reproducible-builds convention, so a replay that runs on a later
   day produces byte-identical packages.
