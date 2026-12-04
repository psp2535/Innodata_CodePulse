# Click Task Factory: Innodata AI Hackathon, Track 1

**Team CodePulse:** Pathange Sai Pranav · Chakali Surendra · Satwik Duppala · Gedela Sasidhar Chakrapani

An automated pipeline that reads [`pallets/click`](https://github.com/pallets/click) at a
pinned release commit and keeps producing **validated, Harbor 0.25 feature-development
tasks**. Each task has a specification, a reference patch and hidden tests that are proven to
fail before the feature exists and pass after it. The pipeline does not hand-craft tasks.
It proposes features, rejects anything that already exists upstream, implements them,
and executes every claim it makes. Then it repairs itself from the execution
results.

| | |
|---|---|
| Repository | `pallets/click` (Python, pytest) |
| Base commit | `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` = release tag **8.5.1**; full suite green |
| Output | [`tasks/click-8.5.1/`](tasks/click-8.5.1): 5 tasks, one per variation category |
| Evidence | [`evidence/REPORT.md`](evidence/REPORT.md), generated from the machine-written JSON evidence |
| Design doc | [`docs/TECHNICAL.md`](docs/TECHNICAL.md) |
| Demo script | [`docs/DEMO.md`](docs/DEMO.md) |

## Results of the recorded run

| Task (`tasks/click-8.5.1/…`) | Category | fail_to_pass | pass_to_pass | Mutants killed | Repair rounds | **Harbor** nop / oracle |
|---|---|---|---|---|---|---|
| [`option-file-envvar-secrets`](tasks/click-8.5.1/option-file-envvar-secrets/instruction.md): `Option(file_envvar=...)`, Docker-style `*_FILE` secrets | value-sources | 38 | 2331 | 32/32 | 2 | 0.0 / 1.0 |
| [`prompt-max-attempts-limit`](tasks/click-8.5.1/prompt-max-attempts-limit/instruction.md): `max_attempts` for `prompt`/`confirm`/options | terminal-ui | 22 | 2332 | 34/34 | 1 | 0.0 / 1.0 |
| [`duration-parameter-type-timedelta`](tasks/click-8.5.1/duration-parameter-type-timedelta/instruction.md): `click.Duration` → `timedelta` | param-type | 58 | 2331 | 38/40 | 1 | 0.0 / 1.0 |
| [`option-help-group-sections`](tasks/click-8.5.1/option-help-group-sections/instruction.md): `Option(help_group=...)` help sections | help-output | 18 | 2331 | 25/25 | 2 | 0.0 / 1.0 |
| [`group-unique-prefix-matching`](tasks/click-8.5.1/group-unique-prefix-matching/instruction.md): opt-in unique-prefix subcommands | command-dispatch | 25 | 2330 | 29/29 | 1 | 0.0 / 1.0 |

- 12 candidates proposed; all passed the novelty gates (AST-checked against 8.5.1 and upstream
  `main`); 5 selected, one per category; minimum pairwise task distance 0.77.
- Every task needed at least one repair round. The factory's own feedback caught solutions
  that broke `to_info_dict()` regression tests, and specs that did not quote asserted messages.
- 25/25 compliance checks per task, including Harbor 0.25 `TaskConfig` validation; `harbor lint`
  reports only the intentional `shared-verifier`.
- **Reproducible:** an offline replay (`--llm replay`, 18/18 recorded calls, no API key, $0)
  rebuilds all 5 tasks with the same repair trails. Followed by
  `calibrate --from evidence/linux_calibration.json`, **70/70 task files are byte-identical** to
  `tasks/`. See [`evidence/replay_reproduction.json`](evidence/replay_reproduction.json).
- **Official validation matrix passed:** `harbor run -a nop` gave **0.0** and `harbor run -a oracle`
  gave **1.0** for all 5 tasks, inside each task's Docker image on Linux, in GitHub Actions run
  [47093440068](https://github.com/psp2535/Innodata_CodePulse/actions/runs/47093440068). The packaged
  grader also gave 0.0 / 1.0 on the Linux runner. Results are imported into `evidence/` with
  `python -m taskfactory ci-evidence --run 47093440068`.
- **Judge-style end-to-end run:** in CI run
  [47162087576](https://github.com/psp2535/Innodata_CodePulse/actions/runs/47162087576), a clean
  Linux runner executed `python -m taskfactory --llm replay run` with no API key. It regenerated
  all 5 tasks from scratch, with the same fail_to_pass counts and the same repair trails, and the
  official Harbor matrix on the regenerated packages gave nop **0.0** and oracle **1.0** for every
  task.
- The test lists were calibrated for Linux, the Harbor platform: 27 Windows-only regression ids
  were dropped and one `os.pathsep`-dependent feature id was renamed. See the
  [evidence report](evidence/REPORT.md) and [`evidence/MANUAL_FIXES.md`](evidence/MANUAL_FIXES.md).
- Generation cost: 17 Claude Opus 5.5 calls, about $11 at list price, about 35 minutes of model time.

## Where to find each judging criterion

| Criterion (weight) | Where to look |
|---|---|
| Working implementation (25%) | `python -m taskfactory --llm replay run` reproduces everything offline; `python -m pytest tests` covers the factory's unit tests; [`evidence/logs/`](evidence/logs) |
| Accuracy and validation (25%) | [`evidence/REPORT.md`](evidence/REPORT.md): validation matrix per task (local and Harbor), mutation kill rates, repair trails, failure cases; per-task `grading.json`, `mutation.json`, `attempts.json` under [`evidence/tasks/`](evidence/tasks) |
| Meaningful variation (20%) | one task per behaviour category, max-min selection, pairwise distance matrix ([`evidence/diversity.json`](evidence/diversity.json)), ledger-based deduplication |
| Originality and engineering (15%) | AST novelty proof against base **and** upstream `main`, packaged-grader parity, anti-tamper test reset, record/replay LLM layer, self-repair from execution feedback |
| Practical impact and clarity (15%) | specs written as feature requests with exact strings, implementation-agnostic hidden tests, [`docs/TECHNICAL.md`](docs/TECHNICAL.md) |

## Pipeline at a glance

```
prepare ──► ideate ──► novelty gates ──► diversity selection ──► synthesize ──► validate (G1–G6) ──► package ──► verify ──► harbor
   │           │            │                    │                   │               │   ▲                         │           │
 clone,      LLM        AST symbol index     one task per        spec + patch   repair loop (machine                 packaged    official
 verify     proposes    of base AND         category, max-min    + hidden       feedback: failing tests,             grader on   nop / oracle
 base,      12 ideas    upstream main;      distance over        tests          regressions, surviving               fresh       + lint +
 green                  changelog           module & rules                      mutants, spec gaps)                  worktrees   recalibration
 baseline               similarity
```

Validation gates applied to every task before it is packaged:

| Gate | What is executed / checked |
|---|---|
| G1 structure | edits apply to the base files, solution changes library code, no syntax errors, new test module |
| G2 matrix | the *packaged grader* runs the full suite on base (nop) and base + solution (oracle); derives `fail_to_pass` / `pass_to_pass`; all feature tests pass with the solution; zero regressions; ≥ 6 discriminating tests |
| G3 stability | final grader config re-run twice: nop must give **0.0**, oracle **1.0**, every run |
| G4 alignment | every string a hidden test asserts on is quoted in `instruction.md`; every new public symbol is named; no test/solution leakage |
| G5 mutation | mutants of the reference solution (hunk reverts and 11 AST operators); the hidden tests must kill at least 70% of them |
| G6 review | LLM reviewer with Harbor-rubric criteria; blocking failures go back to repair |

## Quick start

Requirements: Python ≥ 3.11 and git. Docker and Harbor are needed only for the official
Harbor matrix.

```bash
git clone <this repo> && cd task-factory
python -m pip install -e ".[harbor]"          # harbor==0.25.*; add ".[anthropic]" for live API generation

# 1. Reproduce the whole pipeline offline (recorded model responses, no API key needed)
python -m taskfactory --llm replay run

# 2. Official validation matrix (Docker must be running)
python -m taskfactory harbor                 # nop -> 0.0, oracle -> 1.0 for every task, plus harbor lint
bash scripts/harbor_matrix.sh                # same check with plain `harbor run` commands (PowerShell: scripts\harbor_matrix.ps1)
```

Plain Harbor commands for one task (exactly as in the hackathon guide):

```bash
harbor run -p tasks/click-8.5.1/<task> -a nop    -k 1 -o jobs/nop    --no-delete -y   # expected reward 0.0
harbor run -p tasks/click-8.5.1/<task> -a oracle -k 1 -o jobs/oracle --no-delete -y   # expected reward 1.0
```

### Generate new tasks (live model)

```bash
# Backend A: Claude Code CLI in headless mode (uses your Claude Code login)
python -m taskfactory --llm claude-code run --target 5
# Backend B: Anthropic API
export ANTHROPIC_API_KEY=...   # keep keys in environment variables only
python -m taskfactory --llm anthropic run --target 5
```

`--llm auto` (the default) replays a recorded response when one exists and calls the live
backend otherwise. To produce a fresh batch, move `llm_cache/` and `evidence/ledger.json` aside.
The ledger also makes the factory continuous: each new ideation round sees the tasks already
produced and must propose different ones.

### Individual stages

| Command | Purpose |
|---|---|
| `python -m taskfactory prepare` | clone, verify tag → SHA, build the local test env, record the green baseline, profile the repo |
| `python -m taskfactory ideate --round N` | LLM proposals, novelty gates, diversity selection → `evidence/candidates.json` |
| `python -m taskfactory build [--only slug ...]` | synthesize → validate → repair → package → verify |
| `python -m taskfactory verify` | Docker-free nop/oracle check of every packaged task, using only its files |
| `python -m taskfactory harbor` | official Harbor nop/oracle + lint, with automatic `pass_to_pass` recalibration |
| `python -m taskfactory lint` | `harbor lint --json` on every task |
| `python -m taskfactory check` | static audit of every package against the hackathon spec: 25 checks, including Harbor's own `TaskConfig` validation |
| `python -m taskfactory mutate` | re-run mutation testing of every package from its own files (no LLM) |
| `python -m taskfactory render-env` | re-render every `environment/Dockerfile` from the config (e.g. after changing the base-image digest) |
| `python -m taskfactory report` | regenerate `evidence/REPORT.md` and `evidence/metrics.json` |
| `python -m pytest tests` | unit tests of the factory (`TASKFACTORY_INTEGRATION=1` adds the end-to-end validator test) |

Global options: `--llm {auto,replay,anthropic,claude-code}`, `--tasks-dir DIR` and `--evidence-dir DIR`
(e.g. replay into a fresh folder and `diff -r` it against `tasks/`), `--config FILE`, `-v`.

**Windows:** set `PYTHONUTF8=1` before running the `harbor` CLI. Harbor otherwise reads task
files and prints with the legacy code page and fails on non-ASCII text. The factory sets
this automatically when it calls Harbor.

### Continuous integration (official matrix without local Docker)

`.github/workflows/validate.yml` runs on every push: the unit tests, then package
verification + `check` + `lint`, and then **`harbor run` nop/oracle for every task on a
Linux runner with Docker**. Rewards, `grading.json` files and logs are uploaded as build
artifacts. Pushing the repository to GitHub is therefore enough to produce official Harbor
evidence.

### Run in Docker (Linux/macOS judges)

```bash
docker compose build
docker compose run --rm factory python -m taskfactory --llm replay run
```

The compose file mounts the checkout at the same absolute path and forwards the Docker
socket, so Harbor's task containers run on the host daemon.

## Task package layout (Harbor 0.25)

```
tasks/click-8.5.1/<slug>/
├── instruction.md            # the only file the evaluated agent sees
├── task.toml                 # Harbor config; [metadata] base_commit (40 chars), repo, licence, counts
├── README.md                 # task card for human reviewers
├── environment/Dockerfile    # python:3.14-slim, git fetch --depth 1 of base_commit, pip install -e . pytest==9.0.2
├── solution/solve.sh         # oracle: git apply solution.patch
├── solution/solution.patch   # reference implementation (git diff vs base_commit)
└── tests/
    ├── test.sh               # Harbor verifier entrypoint -> run_tests.py
    ├── run_tests.py          # restore repo tests (anti-tamper), install hidden tests, pytest, grade
    ├── task_results_plugin.py# exact per-node-id outcomes
    ├── fail_to_pass.json     # SWE-bench style
    ├── pass_to_pass.json
    ├── task_config.json
    └── feature_tests/test_<feature>.py
```

Reward follows the specification exactly: if any `pass_to_pass` test fails, the reward is 0.0;
otherwise it is the share of passing `fail_to_pass` tests. If the grader crashes, no reward
file is written, which Harbor reports as `null`.

## Models and tools used (declared as required)

- **Claude Opus 5.5** (`claude-opus-5-5`, effort `high`): ideation, synthesis, repair and
  review. Called through the Claude Code CLI in headless mode (`claude -p` with tools, MCP
  servers and settings disabled, and JSON-schema output), or through the Anthropic Python SDK.
- **Claude Code** was used as a coding assistant while building this repository.
- Harbor 0.25.0, pytest 9.0.2 (from click's `uv.lock`), git and Docker.

## Repository layout

```
taskfactory/    pipeline (config, gitrepo, profile, ideation, synthesis, edits, runner,
                validation, mutation, quality, packager, harbor, report, pipeline, cli)
taskfactory/templates/  files copied into every task (grader, plugin, test.sh, solve.sh, Dockerfile)
configs/click.toml      repository, commit, environment, factory and model settings
tasks/                  generated task packages (sample output)
evidence/               validation evidence: logs, per-task attempts, mutation reports, reviews
llm_cache/              recorded model responses (replay = deterministic, offline)
tests/                  unit tests of the factory + hand-written fixture package
```
