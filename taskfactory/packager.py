"""Write a validated task as a Harbor 0.25 task package.

<tasks>/<repo>-<base_ref>/<slug>/
    instruction.md          requirement document (the only file the agent sees)
    task.toml               Harbor config + [metadata] (base_commit, repo, licence, counts)
    README.md               human-readable task card (not used by Harbor at run time)
    environment/Dockerfile  builds the repository at the recorded base commit
    solution/solve.sh       oracle: applies solution.patch
    solution/solution.patch reference implementation (git diff vs base_commit)
    tests/test.sh           Harbor verifier entrypoint
    tests/run_tests.py      grader (restore suite, install feature tests, run pytest, reward)
    tests/task_results_plugin.py
    tests/task_config.json
    tests/fail_to_pass.json SWE-bench style lists of pytest node ids
    tests/pass_to_pass.json
    tests/feature_tests/test_<feature>.py
"""

from __future__ import annotations

import datetime as _dt
import os
import shutil
from pathlib import Path

from taskfactory import __version__
from taskfactory.config import Config
from taskfactory.prompts import ENVIRONMENT_FOOTER
from taskfactory.runner import TEMPLATES, LocalRunner
from taskfactory.util import write_text


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _toml_list(items: list[str]) -> str:
    return "[" + ", ".join(_toml_str(i) for i in items) + "]"


def _build_date() -> str:
    """Build date; honours SOURCE_DATE_EPOCH (reproducible-builds convention) for replays."""
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch:
        return _dt.datetime.fromtimestamp(int(epoch), _dt.timezone.utc).date().isoformat()
    return _dt.date.today().isoformat()


def task_dir_for(cfg: Config, slug: str) -> Path:
    return cfg.tasks_dir / f"{cfg.repo.name}-{cfg.repo.base_ref}" / slug


def render_instruction(cfg: Config, instruction_md: str) -> str:
    footer = ENVIRONMENT_FOOTER.format(
        repo_slug=cfg.repo.slug, base_ref=cfg.repo.base_ref,
        base_commit=cfg.repo.base_commit, source_dir=cfg.repo.source_dir,
    )
    return instruction_md.rstrip() + "\n" + footer


def render_authors(cfg: Config) -> str:
    """The `authors = [...]` line of task.toml (shared by packaging and `render-env`)."""
    items = ", ".join(
        "{ name = %s%s }" % (_toml_str(a["name"]), f", email = {_toml_str(a['email'])}" if a.get("email") else "")
        for a in cfg.factory.authors
    )
    return f"authors = [{items}]"


def render_task_toml(cfg: Config, cand: dict, result: dict) -> str:
    m = result
    lines = [
        'schema_version = "1.4"',
        "artifacts = []",
        "",
        "[task]",
        f"name = {_toml_str(cfg.factory.org + '/' + cfg.repo.name + '-' + cand['slug'])}",
        'version = "1.0.0"',
        f"description = {_toml_str(cand['title'] + ' - ' + cand['summary'][:220])}",
        render_authors(cfg),
        f"keywords = {_toml_list([cfg.repo.name, cfg.repo.language, 'feature-development', cand['category']])}",
        "",
        "[metadata]",
        f"base_commit = {_toml_str(cfg.repo.base_commit)}",
        f"base_ref = {_toml_str(cfg.repo.base_ref)}",
        f"repo = {_toml_str(cfg.repo.slug)}",
        f"repo_url = {_toml_str(cfg.repo.url)}",
        f"language = {_toml_str(cfg.repo.language)}",
        'test_runner = "pytest"',
        f"license = {_toml_str(cfg.repo.license)}",
        f"license_file = {_toml_str(cfg.repo.license_file)}",
        f"license_note = {_toml_str('Repository code is ' + cfg.repo.license + ' (pallets/click). Task specification, tests and reference patch are released under the same licence.')}",
        'task_type = "feature"',
        f"category = {_toml_str(cand['category'])}",
        f"difficulty = {_toml_str(m.get('difficulty') or cand['difficulty'])}",
        f"fail_to_pass_count = {len(m['f2p'])}",
        f"pass_to_pass_count = {len(m['p2p'])}",
        f"mutation_score = {m['mutation']['score'] if m['mutation']['score'] is not None else 0.0}",
        f"generator = {_toml_str('click-task-factory ' + __version__)}",
        f"generator_model = {_toml_str(m.get('model', ''))}",
        f"created = {_toml_str(_build_date())}",
        "",
        "[verifier]",
        f"timeout_sec = {float(cfg.env.verifier_timeout_sec)}",
        'environment_mode = "shared"',
        "",
        "[agent]",
        f"timeout_sec = {float(cfg.env.agent_timeout_sec)}",
        "",
        "[environment]",
        f"build_timeout_sec = {float(cfg.env.build_timeout_sec)}",
        f"cpus = {cfg.env.cpus}",
        f"memory_mb = {cfg.env.memory_mb}",
        'os = "linux"',
        "",
    ]
    return "\n".join(lines)


def render_dockerfile(cfg: Config) -> str:
    return (TEMPLATES / "Dockerfile.tmpl").read_text(encoding="utf-8").format(
        repo_slug=cfg.repo.slug, base_commit=cfg.repo.base_commit, base_ref=cfg.repo.base_ref,
        base_image=cfg.env.base_image, repo_url=cfg.repo.url, install_command=cfg.env.install_command,
    )


def render_readme(cfg: Config, cand: dict, result: dict) -> str:
    mut = result["mutation"]
    rules = "\n".join(f"- {r}" for r in cand["behaviour_rules"])
    return f"""# {cand['title']}

| Field | Value |
|---|---|
| Repository | [{cfg.repo.slug}]({cfg.repo.url}) |
| Base commit | `{cfg.repo.base_commit}` (`{cfg.repo.base_ref}`) |
| Category | `{cand['category']}` |
| Difficulty | {result.get('difficulty') or cand['difficulty']} |
| fail_to_pass tests | {len(result['f2p'])} |
| pass_to_pass tests | {len(result['p2p'])} |
| Mutation score | {mut['killed']}/{mut['evaluated']} = {mut['score']} ({mut.get('equivalent_filtered', 0)} equivalent mutants filtered) |
| Local validation | nop = {result['local_matrix']['nop']}, oracle = {result['local_matrix']['oracle']} |
| Repair rounds | {result['attempts'] - 1} |

**Summary.** {cand['summary']}

**Motivation.** {cand['motivation']}

**Behaviour rules exercised**
{rules}

**Interactions with existing behaviour.** {cand['interactions']}

Validate with Harbor:

```bash
harbor run -p tasks/{cfg.repo.name}-{cfg.repo.base_ref}/{cand['slug']} -a nop -k 1 -o jobs/nop --no-delete -y      # expect 0.0
harbor run -p tasks/{cfg.repo.name}-{cfg.repo.base_ref}/{cand['slug']} -a oracle -k 1 -o jobs/oracle --no-delete -y # expect 1.0
```
"""


def write_package(cfg: Config, runner: LocalRunner, cand: dict, package: dict, result: dict) -> Path:
    out = task_dir_for(cfg, cand["slug"])
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    write_text(out / "instruction.md", render_instruction(cfg, package["instruction_md"]))
    write_text(out / "task.toml", render_task_toml(cfg, cand, result))
    write_text(out / "README.md", render_readme(cfg, cand, result))
    write_text(out / "environment" / "Dockerfile", render_dockerfile(cfg))
    write_text(out / "solution" / "solve.sh", (TEMPLATES / "solve.sh").read_text(encoding="utf-8"), executable=True)
    write_text(out / "solution" / "solution.patch", result["solution_patch"])
    test_name = package["test_file"]["name"]
    runner.stage_tests_dir(out / "tests", {test_name: package["test_file"]["content"]},
                           result["f2p"], result["p2p"])
    write_text(out / ".gitignore", "__pycache__/\n*.pyc\n")
    return out
