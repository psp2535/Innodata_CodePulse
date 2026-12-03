"""Candidate ideation, novelty gating and diversity selection.

1. The LLM proposes N candidates across the variation taxonomy (prompts.CATEGORIES).
2. Deterministic gates reject a candidate when
   * a declared new public symbol already exists at the base commit (AST index),
   * it exists upstream after the base commit (AST index of upstream ``main``),
   * it is textually close to an existing/upcoming changelog entry or an earlier task,
   * it looks like a bug fix, or touches files outside the library source.
3. Max-min diversity selection picks one candidate per category, preferring
   different source modules and dissimilar behaviour rules; the rest become backups.
"""

from __future__ import annotations

import re

from taskfactory.config import Config
from taskfactory.llm import LLMClient
from taskfactory.profile import SymbolIndex, profile_as_prompt
from taskfactory.prompts import CATEGORIES, IDEATE, SCHEMA_IDEATE, SYSTEM_IDEATE
from taskfactory.util import jaccard, slugify, tokens

BUGFIX_WORDS = re.compile(r"\b(fix|fixes|fixed|bug|crash|regression|incorrectly|broken)\b", re.I)
DIFFICULTY_SCORE = {"easy": 0, "medium": 2, "hard": 3}


def propose(llm: LLMClient, cfg: Config, profile: dict, ledger: list[dict], round_no: int) -> list[dict]:
    existing = "\n".join(f"- [{t['category']}] {t['title']}: {t['summary']}" for t in ledger) or "- (none yet)"
    cats = "\n".join(f"- `{k}`: {v}" for k, v in CATEGORIES.items())
    prompt = IDEATE.format(
        profile=profile_as_prompt(profile), count=cfg.factory.candidates_per_round,
        min_categories=min(len(CATEGORIES), cfg.factory.target_tasks + 1), categories=cats,
        existing=existing,
    )
    data = llm.json(f"ideate-r{round_no}", SYSTEM_IDEATE, prompt, SCHEMA_IDEATE, max_tokens=48000)
    out = []
    for c in data["candidates"]:
        c["slug"] = slugify(c.get("slug") or c["title"])
        c["round"] = round_no
        out.append(c)
    return out


def _changelog_bullets(text: str) -> list[str]:
    return [b.strip() for b in re.split(r"(?m)^- ", text) if len(b.strip()) > 20]


def novelty_gate(cand: dict, cfg: Config, base_idx: SymbolIndex, up_idx: SymbolIndex,
                 profile: dict, ledger: list[dict], base_files: set[str]) -> list[str]:
    """Return rejection reasons (empty list = candidate is novel and in scope)."""
    reasons: list[str] = []
    symbols = cand.get("new_symbols", [])
    if not symbols:
        reasons.append("declares no new public symbol (cannot be an opt-in feature)")
    new_top = {s["name"] for s in symbols if s["kind"] == "top_level"}
    for s in symbols:
        kind, owner, name = s["kind"], s["owner"], s["name"]
        label = f"{kind}:{owner}.{name}" if owner else f"{kind}:{name}"
        owner_head = owner.removeprefix("click.").split(".", 1)[0]
        if kind != "top_level" and owner_head not in new_top and not base_idx.owner_known(kind, owner):
            reasons.append(f"{label}: owner `{owner}` not found in the base source")
            continue
        if kind != "top_level" and owner_head in new_top:
            continue  # member/parameter of a class the feature itself introduces
        if base_idx.exists(kind, owner, name):
            reasons.append(f"{label}: already exists at the base commit")
        elif up_idx.exists(kind, owner, name):
            reasons.append(f"{label}: already exists upstream ({cfg.repo.upstream_ref})")

    text = f"{cand['title']} {cand['summary']}"
    if BUGFIX_WORDS.search(cand["title"]):
        reasons.append("title reads like a bug fix")
    cand_tokens = tokens(text + " " + " ".join(cand.get("public_api", [])))
    for bullet in _changelog_bullets(profile["upstream_unreleased"] + "\n" + profile["recent_changes"]):
        sim = jaccard(cand_tokens, tokens(bullet))
        if sim >= 0.5:
            reasons.append(f"too similar ({sim:.2f}) to changelog entry: {bullet[:90]!r}")
            break
    for t in ledger:
        sim = jaccard(cand_tokens, tokens(f"{t['title']} {t['summary']} {' '.join(t.get('public_api', []))}"))
        if sim >= 0.4 or t["slug"] == cand["slug"]:
            reasons.append(f"too similar ({sim:.2f}) to existing task {t['slug']}")
    for f in cand.get("touched_files", []):
        if not f.startswith(cfg.repo.source_dir + "/"):
            reasons.append(f"touches {f}, outside {cfg.repo.source_dir}")
        elif f not in base_files and not f.endswith(".py"):
            reasons.append(f"touched file {f} does not exist")
    return reasons


def _features(c: dict) -> tuple[str, str, set[str]]:
    primary = (c.get("touched_files") or ["?"])[0]
    return c["category"], primary, tokens(" ".join(c.get("behaviour_rules", [])) + " " + c["summary"])


def _distance(a: dict, b: dict) -> float:
    ca, fa, ta = _features(a)
    cb, fb, tb = _features(b)
    return 0.5 * (ca != cb) + 0.2 * (fa != fb) + 0.3 * (1 - jaccard(ta, tb))


def _richness(c: dict) -> float:
    return min(len(c.get("behaviour_rules", [])), 8) + DIFFICULTY_SCORE.get(c.get("difficulty"), 1)


def select_diverse(cands: list[dict], k: int, taken_categories: set[str]) -> list[dict]:
    """Greedy max-min selection; returns the full queue (selected first, then backups)."""
    pool = sorted(cands, key=lambda c: (-_richness(c), c["slug"]))
    chosen: list[dict] = []
    used = set(taken_categories)
    while pool:
        def score(c: dict) -> float:
            dmin = min((_distance(c, s) for s in chosen), default=1.0)
            fresh = 0.0 if c["category"] in used else 1.0
            # category freshness dominates; then distance to already chosen tasks and
            # richness (number of rules + difficulty) weigh about equally.
            return 10 * fresh + 5 * dmin + 0.6 * _richness(c)
        best = max(pool, key=lambda c: (score(c), c["slug"]))
        best["selection_rank"] = len(chosen) + 1
        best["selected"] = len([c for c in chosen if c.get("selected")]) < k and best["category"] not in used
        chosen.append(best)
        used.add(best["category"])
        pool.remove(best)
    return chosen


def diversity_matrix(tasks: list[dict]) -> dict:
    names = [t["slug"] for t in tasks]
    matrix = [[round(_distance(a, b), 2) for b in tasks] for a in tasks]
    off = [matrix[i][j] for i in range(len(tasks)) for j in range(len(tasks)) if i != j]
    return {"tasks": names, "distance": matrix,
            "min_pairwise_distance": min(off) if off else None,
            "categories": sorted({t["category"] for t in tasks})}
