"""Typed access to the factory configuration file (configs/*.toml)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class RepoConfig:
    name: str
    slug: str
    url: str
    base_ref: str
    base_commit: str
    upstream_ref: str
    license: str
    license_file: str
    language: str
    package: str
    source_dir: str
    test_dir: str
    changelog: str
    next_version: str


@dataclass
class EnvConfig:
    base_image: str
    install_command: str
    local_requirements: list[str]
    pytest_args: list[str]
    pytest_timeout_sec: int
    cpus: int
    memory_mb: int
    build_timeout_sec: int
    agent_timeout_sec: int
    verifier_timeout_sec: int


@dataclass
class FactoryConfig:
    org: str
    authors: list[dict]
    target_tasks: int
    candidates_per_round: int
    max_rounds: int
    max_repair_rounds: int
    min_fail_to_pass: int
    min_mutation_score: float
    max_mutants: int
    flake_runs: int


@dataclass
class LLMConfig:
    backend: str
    live_backend: str
    model: str
    effort: str
    cache_dir: str


@dataclass
class Config:
    repo: RepoConfig
    env: EnvConfig
    factory: FactoryConfig
    llm: LLMConfig
    path: Path
    work_dir: Path = field(default_factory=lambda: PROJECT_ROOT / ".work")
    tasks_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "tasks")
    evidence_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "evidence")

    @property
    def cache_dir(self) -> Path:
        p = Path(self.llm.cache_dir)
        return p if p.is_absolute() else PROJECT_ROOT / p


def load_config(path: str | Path) -> Config:
    path = Path(path)
    if not path.is_absolute() and not path.exists():
        path = PROJECT_ROOT / path
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    repo = RepoConfig(**raw["repo"])
    if len(repo.base_commit) != 40 or any(c not in "0123456789abcdef" for c in repo.base_commit):
        raise ValueError("repo.base_commit must be a full 40-character lowercase hex SHA")
    return Config(
        repo=repo,
        env=EnvConfig(**raw["environment"]),
        factory=FactoryConfig(**raw["factory"]),
        llm=LLMConfig(**raw["llm"]),
        path=path,
    )
