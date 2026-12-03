# Technical explanation

This document covers the design decisions, core assumptions, reused components, model
choices and the task-variation strategy of the Click Task Factory. All quantitative
results are in [`evidence/REPORT.md`](../evidence/REPORT.md), which is generated from
machine-written evidence.

## 1. Goal and guiding principle

The factory has to keep producing *realistic* feature-development tasks whose grading is
*provably correct*. The core principle is simple. **The model proposes; execution decides.**
Each property a task must have is checked by running something, not by trusting the
model:

| Property the guide requires | How the factory establishes it |
|---|---|
| Starts from a real commit where all tests pass | `prepare` resolves the release tag to the recorded 40-char SHA and runs the complete suite through the task grader: 2,356 passed, 0 failed |
| Feature, not a bug fix; not existing upstream | AST symbol index of the base commit **and** upstream `main` (28 commits newer): every declared new symbol must be absent from both. Changelog similarity, a bug-fix wording filter and the reviewer criterion `feature_not_bugfix` back this up |
| nop = 0.0 | the packaged grader runs on the untouched base worktree, twice |
| oracle = 1.0 | the packaged grader runs on base + `solution.patch` (applied with `git apply`, as `solve.sh` does), twice |
| Tests detect broken implementations | mutation testing of the reference solution; ≥ 70% of mutants must be killed |
| Requirements are clear | deterministic spec/test alignment, plus an LLM review against Harbor's rubric criteria |
| 5 substantively different tasks | one task per behaviour category, chosen by max-min selection; the distance matrix is in the evidence |

## 2. Architecture

```
taskfactory/
  config.py      typed TOML config (repo, commit, environment, factory, LLM)
  gitrepo.py     mirror clone, LF-only worktrees, base-commit verification, diffs
  profile.py     prompt-sized API outline + AST SymbolIndex (top-level names, class
                 members incl. self.X attributes, parameters, inheritance, decorators)
  ideation.py    proposals -> novelty gates -> max-min diversity selection
  synthesis.py   context building (full source of edited files), synthesis, repair
  edits.py       search/replace application (exact, then whitespace-tolerant), path safety
  runner.py      local execution of the *packaged* grader against a git worktree
  validation.py  gates G1-G6 and machine feedback for the repair loop
  mutation.py    hunk-revert + 11 AST mutation operators restricted to the solution
  quality.py     spec/test alignment, leak checks, LLM review
  packager.py    Harbor 0.25 task directory writer
  harbor.py      official `harbor run` nop/oracle, `harbor lint`, p2p recalibration
  report.py      evidence/REPORT.md + metrics.json
  pipeline.py    orchestration, ledger (continuous production), verification
  llm.py         Claude backends with record/replay
```

### 2.1 Stage by stage

1. **prepare.** Mirror-clone the upstream repo. Every git command runs with
   `core.autocrlf=false`, because Windows defaults would otherwise produce CRLF patches.
   The stage verifies `8.5.1^{commit} == base_commit` and records how far upstream `main`
   has moved past it. It builds a local virtualenv with exactly the task image's Python
   dependencies (`pytest==9.0.2` from click's `uv.lock`) and runs the full suite through
   the same grader that ships in every task. The set of passing node ids becomes the
   `pass_to_pass` baseline.
2. **ideate.** The model gets a compact API outline of all 17 modules (AST-extracted
   signatures and docstring first lines), the test layout, the recent changelog, and the
   *unreleased upstream changelog*, which is marked forbidden. It proposes 12 candidates
   across 8 behaviour categories. Each candidate declares its new public symbols in a
   machine-checkable form (`top_level`, `class_member` or `parameter`, with an owner).
3. **novelty gates.** Each declared symbol is looked up in AST indexes of the base commit
   and of upstream `main`. The lookups resolve inheritance (`Option` → `Parameter`) and
   decorator forwarding (`@click.option(**attrs)` → `Option.__init__`). Unit tests show
   that, for example, `Parameter.spec` and `CliRunner.invoke(context_settings=)` are
   recognised as upstream-only. Changelog and ledger similarity, out-of-scope files and
   bug-fix wording are rejected too.
4. **diversity selection.** A greedy max-min selection over
   `distance = 0.5·[category differs] + 0.2·[primary module differs] + 0.3·(1 − Jaccard(rule tokens))`,
   with category freshness as a hard preference and feature richness (number of rules,
   difficulty) as a tie-breaker. The remaining candidates are an ordered backup queue.
5. **synthesize.** The model receives the full text of every file it may edit at the
   base commit, `__init__.py`, the changelog head, an excerpt of the most related test
   module, and `conftest.py`. It returns `instruction.md`, search/replace edits, a hidden
   test module and a requirement-to-test trace.
6. **validate (G1–G6)**, run in cost order:
   * G1: edits apply to pristine base files, outside `tests/`; the solution changes
     library source and compiles.
   * G2: the packaged grader runs once on base and once on base + solution. From the
     per-node-id outcomes:
     `fail_to_pass` = feature tests that fail on base and pass with the solution;
     `pass_to_pass` = the baseline set, plus feature tests that pass on *both* sides
     (backward-compatibility checks, treated exactly like SWE-bench `PASS_TO_PASS`).
     The gate requires every feature test to pass with the solution, zero regressions,
     at least 6 discriminating tests, and at most a third non-discriminating tests.
   * G3: the final configuration (real fail_to_pass/pass_to_pass lists) is graded again
     `flake_runs` times. nop must be 0.0 and oracle 1.0 on every run.
   * G4: every string literal a test asserts on must be quoted in `instruction.md` or be
     pre-existing click output. Every new symbol must be named, and the spec must not
     mention hidden tests or paste solution code.
   * G5: mutation testing (section 4).
   * G6: LLM review. Blocking criteria: `feature_not_bugfix`,
     `behavior_in_task_description`, `unambiguous`, `implementation_agnostic_tests`.
7. **repair.** When any gate fails, the model receives the original sources, its
   previous package, the diff its edits produced, and the factory's concrete findings:
   pytest failure sections (paths sanitised), regressions, surviving mutants with their
   diffs, spec gaps, or reviewer fixes. It returns a complete corrected package. There
   are up to 3 repair rounds; a candidate that still fails is rejected and the next
   backup in the queue is built.
8. **package and verify.** The Harbor directory is written. Then the package is checked
   *from its own files only*: fresh worktrees, `git apply solution/solution.patch`, and
   `tests/run_tests.py`. That is exactly what Harbor's oracle does, minus Docker.
9. **harbor.** `harbor run -a nop` and `harbor run -a oracle`, exactly as specified, plus
   `harbor lint`. If the nop run in the Linux container shows a `pass_to_pass` test that
   fails *at the base commit*, that test is environment-specific and by definition not
   pass_to_pass. The factory removes it, records the removal, and re-runs both checks.
   Feature tests are never modified at this step.

## 3. Grader design (inside every task)

`tests/test.sh` only calls `python3 /tests/run_tests.py`, a standard-library script that:

1. **Restores the repository test suite** to the base commit (`git checkout <base> -- tests`
   and `git clean`). An agent therefore cannot make regressions "pass" by editing or
   deleting tests. This is the standard SWE-bench reset.
2. Copies the hidden feature tests into `tests/`.
3. Runs pytest **once** over the whole suite with `--continue-on-collection-errors` and a
   20-line plugin that records the outcome of every node id. That avoids parsing terminal
   or JUnit output, and a broken import in one file cannot abort the run.
4. Applies the specified reward rule and writes `reward.txt` plus `grading.json`, which
   lists the failing fail_to_pass and pass_to_pass tests, for diagnosis.

Hidden tests reference new names as `click.NewThing` inside each test, never through a
module-level import. On the old code each test then fails on its own, which gives
meaningful partial credit (a share of fail_to_pass) instead of an all-or-nothing
collection error.

The same file is executed locally by the factory (paths come from `APP_DIR`, `TESTS_DIR`
and `LOG_DIR`), so the grader that validated a task is byte-identical to the grader Harbor
runs.

## 4. Mutation testing

Mutants are generated only from what the solution added or changed, which is what the agent
must write:

* `hunk-revert`: restore one changed region to its base text.
* AST operators on added lines: comparison flips (each operator of chained comparisons),
  `and`/`or` swap, negated `if` conditions, removed `not`, boolean flip, integer +1,
  string corruption in the *middle* of the literal (so substring assertions notice it),
  `return x` → `return None`, removed `raise`, removed call statements, `+`/`-` swap.

Replacement is done on source segments (UTF-8-aware column offsets), so the rest of the
file stays byte-identical and every mutant is `ast.parse`-checked.

**Equivalent-mutant filter.** A mutant whose *behaviour-relevant AST* equals the unmutated
solution is discarded before sampling, and the number discarded is reported. The
comparison removes docstrings, bare class-level annotations (`x: int`) and `@overload`
stubs. In the sample run this removed 21 mutants that reverted only documentation, type
annotations or overload signatures. Such mutants can never be killed and would only make
the score look worse. Up to 40 of the remaining mutants per task are sampled
deterministically and spread evenly over files, lines and kinds. A mutant is
killed when a feature test fails, errors or times out. Survivors are sent back to the
repair step as concrete diffs. The prompt says to add assertions only for behaviour the
spec states, or to specify the behaviour first, so the tests stay implementation-agnostic.

## 5. Task-variation strategy

Variation is enforced at three levels:

1. **Taxonomy.** Eight behaviour categories, each exercising a different part of click's
   architecture: value-level parsing (`param-type`), cross-parameter rules
   (`param-interaction`), presentation (`help-output`), control flow (`command-dispatch`),
   value provenance (`value-sources`), developer tooling (`testing-utilities`), interaction
   (`terminal-ui`) and completion (`shell-completion`). At most one task per category is
   accepted, so no two tasks share the same kind of behaviour.
2. **Max-min selection** over category, primary module and behaviour-rule dissimilarity.
   The pairwise distance matrix of the accepted tasks is in `evidence/diversity.json` and
   in the report.
3. **Ledger.** Every accepted task is recorded in `evidence/ledger.json`. Later ideation
   rounds see it, and candidates whose text is too close to an existing task (Jaccard ≥ 0.4)
   are rejected. This lets the factory keep producing tasks over many runs without
   duplicates.

Renamings cannot pass, because selection works on categories, modules and rule
vocabulary, not titles.

## 6. Model choices

* **Claude Opus 5.5** for every generative step, at effort `high`. Synthesis is the
  hardest step: a coherent spec, a production-quality patch to a mature codebase and
  rigorous tests have to agree with each other. Repair rounds cost far more than a
  stronger first attempt.
* **Structured outputs everywhere.** JSON schemas for candidates, packages and reviews,
  so no free-text parsing is needed.
* **Search/replace edits instead of model-written diffs.** Unified diffs from a model are
  fragile. The factory applies edits (exact match first, then whitespace-tolerant
  matching) and computes `solution.patch` itself with `git diff`.
* **Two interchangeable live backends:** the Claude Code CLI in headless mode, with tools,
  MCP servers, settings and slash commands disabled so it behaves like a plain model call
  with about 1.4K tokens of overhead; or the Anthropic Python SDK (streaming, adaptive
  thinking, `output_config.format`, server-side refusal fallback).
* **Record/replay.** Every live response is stored in `llm_cache/` with its prompt hash,
  model, token usage and cost. `--llm replay` reproduces the complete pipeline offline
  and deterministically, so judges need no API key. Recordings are keyed by stable call
  ids (stage, candidate, attempt) rather than prompt bytes, because prompts include
  machine-specific details from earlier steps. A changed prompt is reported as drift,
  not as a failure.

## 7. Reused components

* **Harbor 0.25**: task format, `nop`/`oracle` agents, `harbor lint`; the reward files
  follow its verifier contract (`/logs/verifier/reward.txt`).
* **pytest**, the repository's own test runner and pinned version; no extra test
  dependency (no pytest-json-report or ctrf; a 20-line plugin is enough).
* **git** for worktrees, `git apply` and `git diff`.
* Python standard library `ast` and `difflib` for the symbol index, mutation and diffs.
* The SWE-bench conventions `FAIL_TO_PASS`, `PASS_TO_PASS` and resetting test files
  before grading.

## 8. Core assumptions and limitations

* **Shared verifier container.** Like Harbor's own adapter template and SWE-bench, the
  verifier runs in the agent's container (`environment_mode = "shared"`). `harbor lint`
  reports `shared-verifier` as a recommendation; the grader mitigates the tampering risk
  by restoring the repository's tests from git before every run. A separate verifier
  would need artifact transfer of the agent's source tree and was judged riskier for
  repeatability.
* **Local validation platform.** The factory's local matrix runs on the developer's OS
  (the recorded sample run used Windows 11 and Python 3.14). The task image is
  `python:3.14-slim` (Linux). Skipped tests count as non-failing for regressions, so
  platform-specific skips are harmless, and the Harbor stage recalibrates
  `pass_to_pass` from a real Linux nop run if needed.
* **Network.** Building the image fetches the base commit from GitHub and pip packages
  from PyPI. Tests never use the network.
* **Image pinning.** The base image is pinned to a Python minor version
  (`python:3.14-slim`) rather than a digest, which trades bit-for-bit reproducibility for
  robustness against tag removal. pytest is pinned exactly.
* **The model reviewer is advisory.** Only its blocking criteria gate a task; all
  verdicts are kept in `evidence/tasks/<slug>/review.json`.

## 9. Evaluation-platform calibration and CI evidence

pytest node ids can depend on the platform. Windows-only tests are skipped on Linux,
and parametrize values may embed `os.sep` or `os.pathsep`. The sample tasks were generated
on Windows but are graded by Harbor on Linux, so the factory calibrates them on the
evaluation platform:

1. `python -m taskfactory calibrate` (run in CI on Linux) re-derives the lists from fresh
   nop/oracle runs and reports the differences. It never rewrites a task whose feature
   tests or solution misbehave there.
2. `python -m taskfactory calibrate --from evidence/linux_calibration.json` applies the result:
   * it drops pass_to_pass ids that don't pass at base on Linux;
   * it renames a fail_to_pass id only when the same test function has the same number of
     Linux ids that fail on base and pass with the solution;
   * it records `calibrated_platform` in `task.toml`.
3. CI publishes its Linux verify, calibration and official Harbor results as public
   annotations (job logs need admin rights). `python -m taskfactory ci-evidence --run <id>`
   imports them into `evidence/`.

In the sample run, Linux calibration removed 27 Windows-only regression ids per task and
renamed one feature id. GitHub Actions run 47093440068 then gave Harbor nop **0.0** and
oracle **1.0** for all five tasks.

Reproduction: `python -m taskfactory --llm replay run`, followed by
`calibrate --from evidence/linux_calibration.json`, rebuilds the committed packages
byte for byte on the generation platform. Set `SOURCE_DATE_EPOCH` so the `created` date
matches. On Linux, `run` derives the Linux lists natively.
