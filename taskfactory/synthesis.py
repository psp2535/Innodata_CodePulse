"""Task synthesis: specification + reference implementation + hidden tests.

The model receives the *full* text of every source file it may edit (at the base
commit), the package's ``__init__.py`` and the changelog head, plus an excerpt of the
most related existing test module for style.  Repairs resend the original sources and
the factory's validation report, and ask for a complete corrected package.
"""

from __future__ import annotations

import json
import re

from taskfactory.config import Config
from taskfactory.gitrepo import Repo
from taskfactory.llm import LLMClient
from taskfactory.prompts import REPAIR, SCHEMA_SYNTH, SYNTH, SYNTH_RULES, SYSTEM_SYNTH

# Most related existing test module per source module (style reference only).
STYLE_TESTS = {
    "types.py": "tests/test_types/test_Choice.py",
    "core.py": "tests/test_options.py",
    "decorators.py": "tests/test_command_decorators.py",
    "formatting.py": "tests/test_formatting.py",
    "testing.py": "tests/test_testing.py",
    "termui.py": "tests/test_termui.py",
    "shell_completion.py": "tests/test_shell_completion.py",
    "utils.py": "tests/test_utils/test_echo.py",
    "exceptions.py": "tests/test_exceptions/test_FileError.py",
    "parser.py": "tests/test_parser.py",
}


def candidate_card(cand: dict) -> str:
    keep = ["slug", "title", "category", "summary", "motivation", "behaviour_rules", "public_api",
            "new_symbols", "touched_files", "interactions", "difficulty"]
    return json.dumps({k: cand[k] for k in keep if k in cand}, indent=2)


def source_files_for(cfg: Config, repo: Repo, cand: dict) -> dict[str, str]:
    base = cfg.repo.base_commit
    all_src = set(repo.list_files(base, cfg.repo.source_dir))
    wanted = [f for f in cand.get("touched_files", []) if f in all_src]
    for extra in (f"{cfg.repo.source_dir}/__init__.py",):
        if extra not in wanted:
            wanted.append(extra)
    files = {rel: repo.show(base, rel) or "" for rel in wanted}
    changelog = repo.show(base, cfg.repo.changelog) or ""
    files[cfg.repo.changelog] = "\n".join(changelog.splitlines()[:40]) + "\n... (rest of file unchanged)\n"
    return files


def render_sources(files: dict[str, str]) -> str:
    return "\n\n".join(f"### {rel}\n```\n{text}\n```" for rel, text in files.items())


def test_style(cfg: Config, repo: Repo, cand: dict) -> str:
    base = cfg.repo.base_commit
    chosen = None
    for rel in cand.get("touched_files", []):
        mod = rel.rsplit("/", 1)[-1]
        if mod in STYLE_TESTS and mod != "__init__.py":
            chosen = STYLE_TESTS[mod]
            break
    chosen = chosen or "tests/test_basic.py"
    style = repo.show(base, chosen) or ""
    conftest = repo.show(base, f"{cfg.repo.test_dir}/conftest.py") or ""
    excerpt = "\n".join(style.splitlines()[:90])
    return f"### {chosen} (first 90 lines)\n```python\n{excerpt}\n```\n\n### tests/conftest.py\n```python\n{conftest}\n```"


def existing_test_names(cfg: Config, repo: Repo) -> set[str]:
    return {p.rsplit("/", 1)[-1] for p in repo.list_files(cfg.repo.base_commit, cfg.repo.test_dir)}


def _rules(cfg: Config) -> str:
    return SYNTH_RULES.replace("{next_version}", cfg.repo.next_version)


def synthesize(llm: LLMClient, cfg: Config, repo: Repo, cand: dict) -> dict:
    files = source_files_for(cfg, repo, cand)
    prompt = SYNTH.format(
        candidate=candidate_card(cand), base_ref=cfg.repo.base_ref, base_commit=cfg.repo.base_commit,
        next_version=cfg.repo.next_version, sources=render_sources(files),
        test_style=test_style(cfg, repo, cand), rules=_rules(cfg),
    )
    return llm.json(f"synth-{cand['slug']}-a0", SYSTEM_SYNTH, prompt, SCHEMA_SYNTH)


def sanitize(text: str, paths: list[str]) -> str:
    """Make validation output machine-independent before it is sent to the model."""
    for p in sorted(paths, key=len, reverse=True):
        if p:
            text = text.replace(p, "/app").replace(p.replace("\\", "/"), "/app")
    text = re.sub(r"0x[0-9a-fA-F]{6,}", "0x?", text)
    text = re.sub(r"in \d+\.\d+s", "in ?s", text)
    return text.replace("\\", "/")


def repair(llm: LLMClient, cfg: Config, repo: Repo, cand: dict, previous: dict,
           solution_diff: str, problems: list[str], attempt: int) -> dict:
    files = source_files_for(cfg, repo, cand)
    problem_text = "\n".join(f"{i}. {p}" for i, p in enumerate(problems, 1))
    prompt = REPAIR.format(
        candidate=candidate_card(cand), base_ref=cfg.repo.base_ref, base_commit=cfg.repo.base_commit,
        next_version=cfg.repo.next_version, sources=render_sources(files),
        test_style=test_style(cfg, repo, cand), instruction=previous["instruction_md"],
        solution_diff=solution_diff or "(edits could not be applied)",
        test_name=previous["test_file"]["name"], tests=previous["test_file"]["content"],
        problems=problem_text, rules=_rules(cfg),
    )
    return llm.json(f"repair-{cand['slug']}-a{attempt}", SYSTEM_SYNTH, prompt, SCHEMA_SYNTH)
