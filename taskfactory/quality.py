"""Task-quality gates.

Deterministic checks (cheap, run on every attempt):
* spec/test alignment - every user-visible string a hidden test asserts on must be
  quoted in instruction.md (or be pre-existing click output), and every new public
  symbol must be named in the instruction;
* no leakage - the instruction must not mention hidden tests or paste solution code;
* instruction hygiene - length and structure.

LLM review (once the deterministic gates pass): Harbor-rubric style criteria; the
blocking ones are fed back into the repair loop, the rest are recorded as evidence.
"""

from __future__ import annotations

import ast
import re

from taskfactory.llm import LLMClient
from taskfactory.prompts import JUDGE, JUDGE_CRITERIA, SCHEMA_JUDGE, SYSTEM_JUDGE

BLOCKING_CRITERIA = {"feature_not_bugfix", "behavior_in_task_description", "unambiguous",
                     "implementation_agnostic_tests"}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def asserted_strings(test_src: str) -> list[str]:
    """String literals (>= 8 chars, containing a space or punctuation) inside asserts."""
    try:
        tree = ast.parse(test_src)
    except SyntaxError:
        return []
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            for sub in ast.walk(node.test):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    s = sub.value.strip()
                    if len(s) >= 8 and re.search(r"[A-Za-z]", s) and re.search(r"[\s'\".:,!?-]", s):
                        found.append(s)
    return sorted(set(found))


PLATFORM_ATTRS = {("os", "sep"), ("os", "pathsep"), ("os", "linesep"), ("os", "name"), ("sys", "platform"),
                  ("os", "altsep")}


def platform_dependent_params(test_src: str) -> list[str]:
    """Test functions whose ``@pytest.mark.parametrize`` arguments use platform values.

    Such values end up in pytest node ids (``test_x[a;b]`` on Windows, ``test_x[a:b]`` on
    Linux), so fail_to_pass ids computed on one platform would not exist on the other."""
    try:
        tree = ast.parse(test_src)
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for deco in node.decorator_list:
            if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)
                    and deco.func.attr == "parametrize"):
                continue
            for sub in ast.walk(deco):
                if (isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name)
                        and (sub.value.id, sub.attr) in PLATFORM_ATTRS) or (
                        isinstance(sub, ast.Name) and sub.id in {"WIN", "IS_WINDOWS"}):
                    found.append(node.name)
                    break
    return sorted(set(found))


def static_checks(candidate: dict, package: dict, solution_patch: str, known_text: str) -> list[str]:
    problems: list[str] = []
    instruction = package["instruction_md"]
    norm_instr = _norm(instruction)
    test_src = package["test_file"]["content"]
    test_name = package["test_file"]["name"]

    words = len(instruction.split())
    if words < 200:
        problems.append(f"instruction.md is too short ({words} words); specify every tested behaviour")
    if not re.search(r"(?m)^#\s+\S", instruction):
        problems.append("instruction.md must start with a `# Title` heading")
    lowered = instruction.lower()
    if test_name.lower() in lowered or "hidden test" in lowered or "fail_to_pass" in lowered:
        problems.append("instruction.md must not mention the hidden tests or their file name")

    missing = []
    norm_known = _norm(known_text)
    for s in asserted_strings(test_src):
        ns = _norm(s)
        if ns in norm_instr or ns in norm_known:
            continue
        missing.append(s)
    if missing:
        shown = "; ".join(repr(m) for m in missing[:8])
        problems.append(
            "spec/test alignment: the tests assert on these strings that instruction.md does not "
            f"state verbatim (quote them in the spec or relax the assertions): {shown}"
        )

    for sym in candidate.get("new_symbols", []):
        if sym["name"] not in instruction:
            problems.append(f"instruction.md never names the new public symbol `{sym['name']}`")

    added = [l[1:].strip() for l in solution_patch.splitlines()
             if l.startswith("+") and not l.startswith("+++")]
    leaked = [l for l in added if len(l) > 45 and not l.startswith(("#", "-", "*", '"""', "..")) and l in instruction]
    if len(leaked) >= 3:
        problems.append(f"instruction.md contains {len(leaked)} verbatim lines of the reference solution (leak)")
    return problems


def static_warnings(package: dict) -> list[str]:
    """Non-blocking findings, recorded in the evidence.

    Platform-dependent parametrize ids are a warning rather than a gate: the synthesis
    prompt forbids them, ``taskfactory calibrate`` on the evaluation platform fixes the
    id lists of any that slip through, and keeping recorded runs replayable matters more
    than re-generating an otherwise valid task."""
    found = platform_dependent_params(package["test_file"]["content"])
    if not found:
        return []
    return [f"platform-dependent test ids in {found} (parametrize uses os.sep/os.pathsep/sys.platform-like "
            "values); fail_to_pass ids must be calibrated on the evaluation platform"]


def llm_review(llm: LLMClient, call_id: str, package: dict, solution_patch: str) -> dict:
    criteria = "\n".join(f"- **{k}**: {v}" for k, v in JUDGE_CRITERIA.items())
    prompt = JUDGE.format(
        instruction=package["instruction_md"],
        test_name=package["test_file"]["name"],
        tests=package["test_file"]["content"],
        solution_diff=solution_patch,
        criteria=criteria,
    )
    review = llm.json(call_id, SYSTEM_JUDGE, prompt, SCHEMA_JUDGE, max_tokens=32000)
    failed = [c for c in review["criteria"] if c["verdict"] == "fail"]
    review["blocking_failures"] = [c["name"] for c in failed if c["name"] in BLOCKING_CRITERIA]
    review["non_blocking_failures"] = [c["name"] for c in failed if c["name"] not in BLOCKING_CRITERIA]
    review["passed"] = not review["blocking_failures"]
    return review
