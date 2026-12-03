"""Static repository analysis.

* ``build_profile``  - a compact, prompt-sized map of the public API, test layout and
  changelog of the repository at the base commit.
* ``SymbolIndex``    - an AST index of every top-level name, class member and
  function parameter, built for the base commit *and* for upstream ``main``. The
  novelty gate uses it to prove that a proposed feature's new public symbols do not
  already exist at the base commit or anywhere upstream.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

from taskfactory.config import Config
from taskfactory.gitrepo import Repo


# ---------------------------------------------------------------------------
# Symbol index
# ---------------------------------------------------------------------------
@dataclass
class ClassInfo:
    name: str
    bases: list[str]
    members: set[str] = field(default_factory=set)
    params: dict[str, set[str]] = field(default_factory=dict)  # method -> params


@dataclass
class SymbolIndex:
    ref: str
    top_level: set[str] = field(default_factory=set)
    classes: dict[str, ClassInfo] = field(default_factory=dict)
    functions: dict[str, set[str]] = field(default_factory=dict)

    @classmethod
    def build(cls, repo: Repo, ref: str, source_dir: str) -> "SymbolIndex":
        idx = cls(ref=ref)
        for rel in repo.list_files(ref, source_dir):
            if not rel.endswith(".py"):
                continue
            src = repo.show(ref, rel)
            if src is None:
                continue
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            idx._index_module(tree)
        return idx

    def _index_module(self, tree: ast.Module) -> None:
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.top_level.add(node.name)
                self.functions[node.name] = _params(node)
            elif isinstance(node, ast.ClassDef):
                self.top_level.add(node.name)
                self.classes[node.name] = self._index_class(node)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                for t in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(t, ast.Name):
                        self.top_level.add(t.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    self.top_level.add((alias.asname or alias.name).split(".")[0])

    @staticmethod
    def _index_class(node: ast.ClassDef) -> ClassInfo:
        info = ClassInfo(name=node.name, bases=[_name(b) for b in node.bases])
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                info.members.add(item.name)
                info.params[item.name] = _params(item)
                for sub in ast.walk(item):
                    if (
                        isinstance(sub, ast.Attribute)
                        and isinstance(sub.value, ast.Name)
                        and sub.value.id == "self"
                        and isinstance(sub.ctx, ast.Store)
                    ):
                        info.members.add(sub.attr)
            elif isinstance(item, ast.Assign):
                for t in item.targets:
                    if isinstance(t, ast.Name):
                        info.members.add(t.id)
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                info.members.add(item.target.id)
        return info

    def _mro(self, cls_name: str) -> list[ClassInfo]:
        out, todo, seen = [], [cls_name], set()
        while todo:
            name = todo.pop(0)
            if name in seen or name not in self.classes:
                continue
            seen.add(name)
            info = self.classes[name]
            out.append(info)
            todo.extend(info.bases)
        return out

    def exists(self, kind: str, owner: str, name: str) -> bool:
        owner = owner.removeprefix("click.").strip()
        if kind == "top_level":
            return name in self.top_level
        if kind == "class_member":
            return any(name in c.members for c in self._mro(owner))
        if kind == "parameter":
            if "." in owner:
                cls_name, meth = owner.split(".", 1)
                return any(name in c.params.get(meth, set()) for c in self._mro(cls_name))
            # decorators such as click.option(...) forward **attrs to Option/Argument/...,
            # so a decorator parameter exists when the target class accepts it.
            decorator_targets = {"option": "Option", "argument": "Argument",
                                 "command": "Command", "group": "Group"}
            if owner in decorator_targets:
                target = decorator_targets[owner]
                return name in self.functions.get(owner, set()) or any(
                    name in c.params.get("__init__", set()) for c in self._mro(target))
            if owner in self.classes:
                return any(name in c.params.get("__init__", set()) for c in self._mro(owner))
            if owner in self.functions:
                return name in self.functions[owner]
            return False
        raise ValueError(f"unknown symbol kind {kind!r}")

    def owner_known(self, kind: str, owner: str) -> bool:
        owner = owner.removeprefix("click.").strip()
        if kind == "top_level":
            return True
        head = owner.split(".", 1)[0]
        return head in self.classes or head in self.functions or head in {
            "option", "argument", "command", "group"}


def _name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return _name(node.value)
    return ""


def _params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    a = fn.args
    names = {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs}
    if a.vararg:
        names.add(a.vararg.arg)
    if a.kwarg:
        names.add(a.kwarg.arg)
    return names - {"self", "cls"}


# ---------------------------------------------------------------------------
# Prompt-sized repository profile
# ---------------------------------------------------------------------------
def _signature(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    a = fn.args
    parts = [x.arg for x in a.posonlyargs + a.args if x.arg not in ("self", "cls")]
    if a.vararg:
        parts.append("*" + a.vararg.arg)
    elif a.kwonlyargs:
        parts.append("*")
    parts += [x.arg for x in a.kwonlyargs]
    if a.kwarg:
        parts.append("**" + a.kwarg.arg)
    return f"{fn.name}({', '.join(parts)})"


def _doc1(node) -> str:
    doc = ast.get_docstring(node) or ""
    first = doc.strip().split("\n\n")[0].replace("\n", " ")
    return (first[:140] + "...") if len(first) > 140 else first


def module_outline(src: str) -> str:
    tree = ast.parse(src)
    lines = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            lines.append(f"  def {_signature(node)}  # {_doc1(node)}")
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            bases = ", ".join(_name(b) for b in node.bases)
            lines.append(f"  class {node.name}({bases})  # {_doc1(node)}")
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                    not item.name.startswith("_") or item.name == "__init__"
                ):
                    lines.append(f"      .{_signature(item)}")
    return "\n".join(lines)


def changelog_sections(text: str, count: int) -> str:
    parts = re.split(r"(?m)^## ", text)
    return "\n## ".join(p.strip() for p in parts[1 : count + 1])


def unreleased_upstream_changes(repo: Repo, cfg: Config) -> str:
    """Changelog sections present upstream but not at the base commit."""
    base = repo.show(cfg.repo.base_commit, cfg.repo.changelog) or ""
    up = repo.show(cfg.repo.upstream_ref, cfg.repo.changelog) or ""
    base_heads = set(re.findall(r"(?m)^## (.+)$", base))
    out = []
    for section in re.split(r"(?m)^## ", up)[1:]:
        head = section.splitlines()[0].strip()
        if head not in base_heads:
            out.append("## " + section.strip())
    return "\n\n".join(out)


def build_profile(repo: Repo, cfg: Config) -> dict:
    base = cfg.repo.base_commit
    modules = {}
    for rel in repo.list_files(base, cfg.repo.source_dir):
        if rel.endswith(".py"):
            src = repo.show(base, rel) or ""
            modules[rel] = {"lines": src.count("\n"), "outline": module_outline(src)}
    tests = {}
    for rel in repo.list_files(base, cfg.repo.test_dir):
        if rel.endswith(".py") and "/test_" in "/" + rel:
            src = repo.show(base, rel) or ""
            tests[rel] = len(re.findall(r"(?m)^\s*def test_", src))
    changelog = repo.show(base, cfg.repo.changelog) or ""
    init_src = repo.show(base, f"{cfg.repo.source_dir}/__init__.py") or ""
    return {
        "repo": cfg.repo.slug,
        "base_ref": cfg.repo.base_ref,
        "base_commit": base,
        "modules": modules,
        "tests": tests,
        "exports": init_src,
        "recent_changes": changelog_sections(changelog, 4),
        "upstream_unreleased": unreleased_upstream_changes(repo, cfg),
    }


def profile_as_prompt(profile: dict) -> str:
    mods = "\n".join(
        f"### {path} ({m['lines']} lines)\n{m['outline']}" for path, m in profile["modules"].items()
    )
    tests = "\n".join(f"  {p}: {n} tests" for p, n in profile["tests"].items())
    return (
        f"# Repository: {profile['repo']} @ {profile['base_ref']} ({profile['base_commit']})\n\n"
        f"## Public API outline (src)\n{mods}\n\n"
        f"## Test files\n{tests}\n\n"
        f"## Recent changelog at the base commit (already implemented)\n{profile['recent_changes']}\n\n"
        f"## Unreleased upstream changes after the base commit (already exist upstream - FORBIDDEN)\n"
        f"{profile['upstream_unreleased'] or '(none)'}\n"
    )
