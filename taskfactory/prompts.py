"""Prompt templates and JSON schemas for every LLM stage.

The prompts encode the task-quality rules of the factory; deterministic gates in
``validation.py`` / ``mutation.py`` / ``quality.py`` then *verify* those rules instead
of trusting the model.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Variation taxonomy.  Every selected task must come from a different category,
# so tasks differ in the behaviour, rules and interactions they exercise.
# ---------------------------------------------------------------------------
CATEGORIES = {
    "param-type": "A new parameter type with its own parsing, normalisation, validation and "
                  "error-reporting rules (value-level behaviour).",
    "param-interaction": "Rules that relate several parameters of one command: constraints, "
                         "dependencies, exclusivity, grouping or precedence (cross-parameter behaviour).",
    "help-output": "How help pages, usage lines or error messages are generated, organised or "
                   "formatted (presentation behaviour).",
    "command-dispatch": "How groups resolve, invoke, chain or alias subcommands, or how the "
                        "context lifecycle/callbacks behave (control-flow behaviour).",
    "value-sources": "Where parameter values come from (environment variables, default maps, "
                     "prompts, files) and how sources are prioritised or reported (provenance behaviour).",
    "testing-utilities": "Capabilities of click.testing (CliRunner / Result) for testing CLI "
                         "applications (developer-tooling behaviour).",
    "terminal-ui": "termui helpers: prompts, confirmations, choices, progress, styling, paging "
                   "or editing (interactive behaviour, testable through CliRunner input/output).",
    "shell-completion": "Shell completion: which candidates are produced and how they are "
                        "filtered, described or rendered (completion behaviour).",
}

SYSTEM_IDEATE = """\
You are a senior maintainer of the open-source Python library pallets/click. You are \
designing realistic feature-development tasks that will be used to evaluate AI coding \
agents. Each task asks an engineer to add a new capability (or an opt-in change to \
existing behaviour) to the library at a pinned release. You know click's design \
philosophy, its public API and the kinds of features its users ask for. You propose \
features a click maintainer could plausibly merge, that are precisely specifiable and \
objectively testable. You never propose bug fixes, refactors, docs-only or typing-only \
changes, and never anything that already exists in click or upstream."""

IDEATE = """\
{profile}

# Your job
Propose {count} candidate feature-development tasks for the repository above.

## Variation categories
Spread the candidates over at least {min_categories} of these categories (the factory \
selects at most one task per category, so variety matters):
{categories}

## Hard requirements for every candidate
1. It is a NEW FEATURE or an OPT-IN CHANGE OF EXISTING BEHAVIOUR. Not a bug fix, refactor, \
performance, docs or typing change. Existing behaviour stays the default (backward compatible): \
all existing tests must keep passing.
2. It does NOT exist at the base commit and does NOT exist upstream (see the "already \
implemented" and "FORBIDDEN" changelog sections above). Do not re-propose those.
3. It is implementable in roughly 40-250 lines of library code in 1-3 files under src/click, \
in pure Python, with no new third-party dependency.
4. It is testable with pytest and click.testing.CliRunner: deterministic, no network, no real \
terminal/TTY, no sleeping/timing, no OS-specific behaviour, no external programs.
5. Every rule can be specified unambiguously: exact public names, argument names, defaults, \
types, precedence and exact error-message text where it matters.
6. It is realistic and useful: describe the user need it serves, as a GitHub feature request would.
7. `new_symbols` lists EVERY new public name the feature introduces, machine-checkable:
   - kind "top_level": a new name exported from the `click` package (owner = "click").
   - kind "class_member": a new method/attribute/property on an existing class (owner = class name, e.g. "Group").
   - kind "parameter": a new keyword argument (owner = "Class" for its constructor, "Class.method", \
or a function name such as "echo"; owner "option" means the @click.option decorator/Option constructor).
   Every listed symbol must NOT exist yet - the factory rejects candidates whose symbols already exist.
8. Candidates must be substantively different from each other and from these already-produced \
tasks (different behaviour, rules or interactions - not renamings or re-wordings):
{existing}

Prefer features with several interacting rules (validation + error reporting + interaction \
with existing click mechanisms such as defaults, envvars, help, multiple=True, nargs, \
prompting or chaining) over trivial one-liners, but keep each feature focused."""

SCHEMA_IDEATE = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "slug": {"type": "string", "description": "kebab-case identifier, 3-6 words"},
                    "title": {"type": "string"},
                    "category": {"type": "string", "enum": list(CATEGORIES)},
                    "summary": {"type": "string"},
                    "motivation": {"type": "string"},
                    "behaviour_rules": {"type": "array", "items": {"type": "string"}},
                    "public_api": {"type": "array", "items": {"type": "string"}},
                    "new_symbols": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "kind": {"type": "string", "enum": ["top_level", "class_member", "parameter"]},
                                "owner": {"type": "string"},
                                "name": {"type": "string"},
                            },
                            "required": ["kind", "owner", "name"],
                            "additionalProperties": False,
                        },
                    },
                    "touched_files": {"type": "array", "items": {"type": "string"}},
                    "interactions": {"type": "string"},
                    "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
                },
                "required": ["slug", "title", "category", "summary", "motivation", "behaviour_rules",
                             "public_api", "new_symbols", "touched_files", "interactions", "difficulty"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["candidates"],
    "additionalProperties": False,
}

# ---------------------------------------------------------------------------
SYSTEM_SYNTH = """\
You are an expert Python engineer and a maintainer of pallets/click. You turn a feature \
proposal into a complete, high-quality evaluation task package: (1) a precise feature \
specification for an engineer who has only the repository, (2) a production-quality \
reference implementation expressed as exact search/replace edits, and (3) a hidden pytest \
suite that verifies the specification. You write idiomatic click code (type hints, \
docstrings, `.. versionadded::`, consistent naming, i18n `_()` for user-facing messages \
where click does so) and rigorous, implementation-agnostic tests."""

SYNTH_RULES = """\
## Output contract

### instruction_md  (the ONLY thing the evaluated engineer will see)
Write it like an excellent feature request / design spec for click. Structure:
- `# <Title>` then a short **Background** paragraph (the user need).
- **Requirements**: a numbered list of normative rules ("must"). Cover every behaviour the \
tests check: public names, signatures, argument names, defaults, accepted values, precedence, \
interactions with existing features, and EXACT user-visible strings (error messages, help \
text fragments) wherever a test asserts on them - quote them verbatim in backticks.
- **Public API**: exact signatures/exports (e.g. "exported as `click.Foo`").
- **Examples**: one or two short code examples with the expected output or exit code.
- **Compatibility**: existing behaviour stays unchanged when the feature is not used.
Do NOT mention hidden tests, test file names, the reference solution, or implementation \
internals (private helper names, which function to edit). Do not describe the environment; \
the factory appends it. 350-1000 words.

### edits  (reference implementation, applied to the repository at the base commit)
- Each edit: `path` (repo-relative), `search` (an exact, contiguous excerpt of the CURRENT \
file content, long enough to be unique - include whole lines, keep indentation exactly), \
`replace` (the new text). Edits to the same file are applied in order.
- `new_files` for files that do not exist yet (usually none).
- Never touch anything under `tests/`. Add a changelog entry: in CHANGES.md insert a new \
section `## Version {next_version}` / `Unreleased` above the first `## Version` heading \
(exact format of the existing sections) with a bullet describing the feature.
- Export new public names from `src/click/__init__.py` when they are top-level.
- Keep existing behaviour as the default; all existing tests must still pass.

### test_file  (hidden tests; installed as `tests/<name>`)
- `name`: `test_<feature_snake_case>.py` (must not collide with existing test files).
- 10-20 focused pytest test functions (parametrize where natural). Each test has a one-line \
docstring naming the requirement number it verifies. Organise with comment section headers.
- Use `click.testing.CliRunner` and the public API only. NEVER import the new names at module \
level (`from click import NewThing` would break collection before the feature exists); write \
`click.NewThing` inside each test so each test fails independently on the old code.
- Cover every numbered requirement, including edge cases, error paths (exit code 2 + exact \
message fragment from the spec), defaults and interactions. Include 1-3 tests that check \
existing behaviour is unchanged when the feature is unused.
- Tests must pass for ANY correct implementation of the spec: assert on observable behaviour \
and on strings quoted in the spec only; no private attributes, no exact full help-page \
snapshots, no reliance on internal call order. Deterministic: no network, sleeps, time, randomness.
- Test ids must be identical on Linux and Windows: never put platform values (`os.sep`, \
`os.pathsep`, `sys.platform`, ...) into `@pytest.mark.parametrize` arguments; compute them \
inside the test body instead.
- Prefer `result.output` for combined output; check `result.exit_code`; use \
`standalone_mode=False` + `pytest.raises` only when the spec says an exception is raised.

### requirement_trace
Map every numbered requirement to the test function names that verify it."""

SYNTH = """\
# Feature proposal
{candidate}

# Repository: pallets/click @ {base_ref} ({base_commit})
Next release version for `versionadded`/changelog: {next_version}

## Source files you may need to edit (full content at the base commit)
{sources}

## Test-suite conventions (excerpt of an existing test file and tests/conftest.py)
{test_style}

{rules}

Produce the complete task package now."""

REPAIR = """\
# Feature proposal
{candidate}

# Repository: pallets/click @ {base_ref} ({base_commit})
Next release version: {next_version}

## Source files at the base commit (edits are applied to THESE, not to your previous result)
{sources}

## Test-suite conventions
{test_style}

# Your previous task package
## instruction_md
{instruction}

## Reference implementation diff produced by your previous edits
```diff
{solution_diff}
```

## Previous hidden test file `{test_name}`
```python
{tests}
```

# Validation report - the factory executed your package and found these problems
{problems}

# What to do
Return the COMPLETE corrected package (same schema). The specification is the source of \
truth: decide for each problem whether the implementation, the tests or the specification \
is wrong, and fix it. Keep everything that already works. Edits are applied to the original \
base files again, so include all edits needed (not a delta on your previous result).

{rules}"""

SCHEMA_SYNTH = {
    "type": "object",
    "properties": {
        "instruction_md": {"type": "string"},
        "edits": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "search": {"type": "string"},
                    "replace": {"type": "string"},
                },
                "required": ["path", "search", "replace"],
                "additionalProperties": False,
            },
        },
        "new_files": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
                "additionalProperties": False,
            },
        },
        "test_file": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "content": {"type": "string"}},
            "required": ["name", "content"],
            "additionalProperties": False,
        },
        "requirement_trace": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "requirement": {"type": "string"},
                    "tests": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["requirement", "tests"],
                "additionalProperties": False,
            },
        },
        "notes": {"type": "string"},
    },
    "required": ["instruction_md", "edits", "new_files", "test_file", "requirement_trace", "notes"],
    "additionalProperties": False,
}

# ---------------------------------------------------------------------------
JUDGE_CRITERIA = {
    "feature_not_bugfix": "The task asks for a new feature or an opt-in behaviour change, not a bug fix, refactor or docs change.",
    "realistic": "A click maintainer could plausibly accept this feature; it serves a real user need and fits click's design.",
    "behavior_in_task_description": "Every behaviour the tests check is stated in instruction.md (names, signatures, defaults, exact strings). FAIL if a test needs a detail that is missing or only implied.",
    "behavior_in_tests": "Every requirement in instruction.md is verified by at least one test.",
    "implementation_agnostic_tests": "Tests check observable behaviour only and would accept any correct implementation (no private names, internal call order or unspecified formatting).",
    "unambiguous": "A competent engineer could implement the spec without guessing; there are no contradictions.",
    "no_solution_leak": "instruction.md does not contain the implementation or hints about private internals.",
    "informative_test_structure": "Tests are well organised with docstrings/comments naming the requirement they check.",
}

SYSTEM_JUDGE = """\
You are a strict reviewer of coding-benchmark tasks (Harbor / SWE-bench style). You check \
that a task is a genuine feature-development task, that the specification and the hidden \
tests agree exactly, and that a capable engineer reading only the specification could make \
all tests pass. Be concrete; quote the offending text."""

JUDGE = """\
# instruction.md (visible to the engineer)
{instruction}

# Hidden tests ({test_name})
```python
{tests}
```

# Reference solution (diff)
```diff
{solution_diff}
```

# Criteria
{criteria}

For each criterion return verdict "pass" or "fail" with a short explanation. In \
`required_fixes` list concrete, actionable changes needed for every failed criterion \
(e.g. "Spec must state the exact message `...` asserted in test_x"). Estimate difficulty \
for a strong engineer: easy (<30 min), medium (30-120 min), hard (>2 h)."""

SCHEMA_JUDGE = {
    "type": "object",
    "properties": {
        "criteria": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "enum": list(JUDGE_CRITERIA)},
                    "verdict": {"type": "string", "enum": ["pass", "fail"]},
                    "explanation": {"type": "string"},
                },
                "required": ["name", "verdict", "explanation"],
                "additionalProperties": False,
            },
        },
        "required_fixes": {"type": "array", "items": {"type": "string"}},
        "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
        "summary": {"type": "string"},
    },
    "required": ["criteria", "required_fixes", "difficulty", "summary"],
    "additionalProperties": False,
}

ENVIRONMENT_FOOTER = """

## Environment

- The `{repo_slug}` repository is checked out at `/app` (release `{base_ref}`, commit `{base_commit}`).
- Implement the feature in the library source under `{source_dir}/`. Do not modify existing tests.
- The package is installed in editable mode; run the existing test-suite with `python -m pytest` from `/app`.
"""
