# Walkthrough demo

## Generated video

The submitted walkthrough video is generated reproducibly from real material:

```bash
python demo/capture.py      # runs the real commands, records their output (evidence goes to a scratch dir)
python demo/make_video.py   # 1080p frames + offline narration (Microsoft Ravi, Indian English male) + subtitles -> MP4
# another installed voice: python demo/make_video.py --voice="Microsoft Heera"
```

- Terminal scenes replay output captured from actually running `prepare`, `ideate --llm replay`,
  the unit tests, `check` and `ci-evidence`.
- The build scene shows the recorded generation log (`evidence/logs/build.log`).
- The package scenes render the committed task files.
- The validation scenes are screenshots of the public GitHub Actions run, taken with headless
  Chrome and saved in `demo/build/shots/`.
- The output is `demo/build/CodePulse_ClickTaskFactory_demo.mp4`. `python demo/make_video.py --preview`
  writes one still per scene.

## Shot list for a live recording (about 6 minutes)

Use this list to record the demo by hand instead. Commands are copy-paste ready. Run each one
once beforehand so you know its output, and record in a terminal with a large font.

## 0. Intro (20 s)
"This is our Track 1 task factory for pallets/click. It turns a pinned release into
validated Harbor tasks. The model proposes, and execution decides."
Show `README.md` → *Pipeline at a glance* diagram.

## 1. Base commit and green baseline (40 s)
```bash
python -m taskfactory prepare
```
Point out: tag `8.5.1` resolves to `cf19179e…` (40 chars), 28 upstream commits after it
are used for the novelty check, and the full suite passes through the task grader.

## 2. Ideation, novelty and diversity (60 s)
```bash
python -m taskfactory --llm replay ideate --round 1
```
Open `evidence/candidates.json`: 12 proposals, each with machine-checkable `new_symbols`.
Show one `rejections` entry (or the unit test proving `CliRunner.invoke(context_settings=)`
is detected as upstream-only):
```bash
python -m pytest tests/test_factory.py -q -k "novelty or symbol or diversity"
```

## 3. Build with the repair loop (90 s)
```bash
python -m taskfactory --llm replay build
```
Narrate the gate log lines: `gate matrix FAILED ...` → `repairing ...` → `mutation score` →
`ACCEPTED ... f2p=.. p2p=..`. Open `evidence/tasks/<slug>/attempts.json` to show the machine
feedback that drove a repair.

## 4. A finished task package (60 s)
Open `tasks/click-8.5.1/<slug>/`:
`instruction.md` (spec only) → `task.toml` (`[metadata] base_commit`) →
`environment/Dockerfile` (depth-1 fetch of the exact commit) → `solution/solution.patch` →
`tests/fail_to_pass.json`, `tests/pass_to_pass.json`, `tests/feature_tests/…`.

## 5. Official Harbor validation matrix (60 s)
```bash
harbor run -p tasks/click-8.5.1/<slug> -a nop    -k 1 -o jobs/nop    --no-delete -y
harbor run -p tasks/click-8.5.1/<slug> -a oracle -k 1 -o jobs/oracle --no-delete -y
python -m taskfactory harbor        # all tasks + lint + recalibration
```
Show reward 0.0 / 1.0, and `grading.json` listing which feature tests failed under nop.

## 6. Mutation evidence and report (40 s)
Open `evidence/REPORT.md`: the funnel, the per-task table, the diversity matrix, the
mutation kill rates, the repair trails and the model usage.

## 7. Close (10 s)
"Fully automated and reproducible offline with recorded model calls; every claim is
backed by an executed check."
