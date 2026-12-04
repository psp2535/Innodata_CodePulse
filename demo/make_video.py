"""Render the walkthrough demo video (1080p MP4 with narration and subtitles).

Inputs (all real):
  demo/build/captures.json      terminal sessions recorded by demo/capture.py
  demo/build/shots/*.png        screenshots of the public GitHub repo / Actions run
  evidence/*, tasks/*           the committed evidence and task packages
Narration uses offline Windows WinRT voices (default: Microsoft Ravi, Indian English male;
choose with --voice="Microsoft Heera" etc.); frames are drawn with Pillow and encoded with ffmpeg.

    python demo/capture.py && python demo/make_video.py
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "demo" / "build"
FRAMES = BUILD / "frames"
AUDIO = BUILD / "audio"
SHOTS = BUILD / "shots"
OUT = BUILD / "CodePulse_ClickTaskFactory_demo.mp4"
TASKS = ROOT / "tasks" / "click-8.5.1"
EV = ROOT / "evidence"

W, H, FPS = 1920, 1080, 10
VOICE = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--voice=")), "Microsoft Ravi")

BG = (13, 17, 23)
PANEL = (22, 27, 34)
PANEL2 = (30, 36, 44)
BORDER = (48, 54, 61)
FG = (201, 209, 217)
DIM = (125, 133, 144)
WHITE = (240, 246, 252)
ACCENT = (88, 166, 255)
GREEN = (63, 185, 80)
RED = (248, 81, 73)
AMBER = (210, 153, 34)
CYAN = (121, 192, 255)
PURPLE = (188, 140, 255)

FONT_DIR = Path("C:/Windows/Fonts")


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    for cand in (FONT_DIR / name, Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")):
        if cand.exists():
            return ImageFont.truetype(str(cand), size)
    return ImageFont.load_default()


MONO = lambda s: font("consola.ttf", s)  # noqa: E731
MONOB = lambda s: font("consolab.ttf", s)  # noqa: E731
SANS = lambda s: font("segoeui.ttf", s)  # noqa: E731
SEMI = lambda s: font("seguisb.ttf", s)  # noqa: E731
BOLD = lambda s: font("segoeuib.ttf", s)  # noqa: E731


def mono_for(text: str, size: int):
    """Consolas has no CJK glyphs; lines containing CJK use Microsoft YaHei (CJK + correct backslash)."""
    if any(ord(c) >= 0x2E80 for c in text) and (FONT_DIR / "msyh.ttc").exists():
        return ImageFont.truetype(str(FONT_DIR / "msyh.ttc"), size)
    return MONO(size)


def S(sub: str, say: str | None = None) -> tuple[str, str]:
    """A narration sentence: subtitle text and (optionally different) spoken text."""
    return sub, say or sub


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def wrap(text: str, fnt, max_w: int) -> list[str]:
    words, lines, cur = text.split(" "), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if fnt.getlength(trial) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def clip(text: str, fnt, max_w: int) -> str:
    if fnt.getlength(text) <= max_w:
        return text
    while text and fnt.getlength(text + "…") > max_w:
        text = text[:-1]
    return text + "…"


def line_color(line: str):
    if any(k in line for k in ("FAILED", "failure", "ERROR", "Error:")):
        return RED
    if any(k in line for k in ("ACCEPTED", "PASS ", "PASSED", " passed", "green", "verified", "success")):
        return GREEN
    if any(k in line for k in ("repairing", "WARNING", "SKIPPED", "skipped")):
        return AMBER
    if " LLM " in line or "mutation score" in line:
        return CYAN
    return FG


def panel(d: ImageDraw.ImageDraw, box, title: str | None = None, dots: bool = True):
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, radius=14, fill=PANEL, outline=BORDER, width=2)
    if title is not None:
        d.rounded_rectangle((x0, y0, x1, y0 + 42), radius=14, fill=PANEL2)
        d.rectangle((x0, y0 + 28, x1, y0 + 42), fill=PANEL2)
        d.line((x0, y0 + 42, x1, y0 + 42), fill=BORDER, width=2)
        if dots:
            for i, c in enumerate((RED, AMBER, GREEN)):
                d.ellipse((x0 + 18 + i * 24, y0 + 14, x0 + 32 + i * 24, y0 + 28), fill=c)
        d.text((x0 + (100 if dots else 18), y0 + 10), title, font=SANS(19), fill=DIM)


# ---------------------------------------------------------------------------
# data
# ---------------------------------------------------------------------------
CAP = json.loads((BUILD / "captures.json").read_text(encoding="utf-8"))
LEDGER = json.loads((EV / "ledger.json").read_text(encoding="utf-8"))
HARBOR = {r["task"]: r for r in json.loads((EV / "harbor_validation.json").read_text(encoding="utf-8"))}
CANDS = json.loads((EV / "candidates.json").read_text(encoding="utf-8"))["round_1"]
CI_RUN = json.loads((EV / "ci_run.json").read_text(encoding="utf-8"))
SHORT = {
    "option-file-envvar-secrets": "Option(file_envvar=...): read secrets from *_FILE paths",
    "prompt-max-attempts-limit": "max_attempts for prompt / confirm / options",
    "duration-parameter-type-timedelta": "click.Duration type -> datetime.timedelta",
    "option-help-group-sections": "Option(help_group=...): grouped help sections",
    "group-unique-prefix-matching": "Group(allow_prefix_matching=True)",
}


def build_log_lines() -> list[str]:
    raw = (EV / "logs" / "build.log").read_text(encoding="utf-8").splitlines()
    keep = []
    first_done = False
    for line in raw:
        if not any(k in line for k in ("INFO", "WARN", "ERROR")) or line.startswith(" "):
            continue
        if "LLM usage" in line:
            keep.append(line)
            continue
        if not first_done:
            keep.append(line)
            if "ACCEPTED" in line:
                first_done = True
                keep.append("   ...")
        elif "ACCEPTED" in line:
            keep.append(line)
    return keep


def tree_lines(task: Path) -> list[str]:
    out = [f"tasks/click-8.5.1/{task.name}/"]
    order = ["instruction.md", "task.toml", "README.md", "environment", "solution", "tests"]
    for top in order:
        p = task / top
        if p.is_dir():
            out.append(f"├── {top}/")
            for sub in sorted(p.rglob("*")):
                if sub.is_file() and "__pycache__" not in str(sub):
                    rel = sub.relative_to(p).as_posix()
                    out.append(f"│   ├── {rel}")
        elif p.exists():
            out.append(f"├── {top}")
    return out


# ---------------------------------------------------------------------------
# scene drawing
# ---------------------------------------------------------------------------
def draw_title(img, d, sc, t, dur):
    d.text((W // 2, 300), "Click Task Factory", font=BOLD(92), fill=WHITE, anchor="mm")
    d.text((W // 2, 395), "Automated, execution-validated feature-development tasks for AI coding agents",
           font=SANS(34), fill=FG, anchor="mm")
    d.text((W // 2, 470), "pallets/click @ 8.5.1  ·  Harbor 0.25  ·  Claude Opus 5.5", font=MONO(28), fill=ACCENT,
           anchor="mm")
    d.rounded_rectangle((W // 2 - 620, 560, W // 2 + 620, 720), radius=18, fill=PANEL, outline=BORDER, width=2)
    d.text((W // 2, 600), "Team CodePulse", font=SEMI(36), fill=WHITE, anchor="mm")
    d.text((W // 2, 660), "Pathange Sai Pranav  ·  Chakali Surendra  ·  Satwik Duppala  ·  Gedela Sasidhar Chakrapani",
           font=SANS(27), fill=FG, anchor="mm")
    d.text((W // 2, 780), "Innodata AI Hackathon  ·  Track 1: Coding Task Factory", font=SANS(28), fill=DIM,
           anchor="mm")


def draw_pipeline(img, d, sc, t, dur):
    stages = [("Prepare", "verify commit,\ngreen baseline"), ("Ideate", "LLM proposes\n12 features"),
              ("Novelty gates", "AST index: base\n+ upstream main"), ("Select", "max-min diversity,\n1 per category"),
              ("Synthesize", "spec + patch +\nhidden tests"), ("Validate", "gates G1-G6\n(executed)"),
              ("Package", "Harbor 0.25\ntask directory"), ("Harbor", "nop = 0.0\noracle = 1.0")]
    bw, bh, gap = 200, 150, 28
    total = len(stages) * bw + (len(stages) - 1) * gap
    x = (W - total) // 2
    y = 330
    for i, (name, sub) in enumerate(stages):
        color = GREEN if name == "Harbor" else (AMBER if name == "Validate" else ACCENT)
        d.rounded_rectangle((x, y, x + bw, y + bh), radius=16, fill=PANEL, outline=color, width=3)
        d.text((x + bw // 2, y + 42), name, font=SEMI(28), fill=WHITE, anchor="mm")
        d.multiline_text((x + bw // 2, y + 100), sub, font=SANS(20), fill=FG, anchor="mm", align="center")
        if i < len(stages) - 1:
            ax = x + bw + 4
            d.line((ax, y + bh // 2, ax + gap - 8, y + bh // 2), fill=DIM, width=4)
            d.polygon([(ax + gap - 6, y + bh // 2), (ax + gap - 16, y + bh // 2 - 8), (ax + gap - 16, y + bh // 2 + 8)],
                      fill=DIM)
        if name == "Validate":
            vx = x
        if name == "Synthesize":
            sx = x
        x += bw + gap
    # repair loop arrow Validate -> Synthesize
    ly = y + bh + 60
    d.line((vx + bw // 2, y + bh, vx + bw // 2, ly), fill=AMBER, width=4)
    d.line((sx + bw // 2, ly, vx + bw // 2, ly), fill=AMBER, width=4)
    d.line((sx + bw // 2, ly, sx + bw // 2, y + bh + 10), fill=AMBER, width=4)
    d.polygon([(sx + bw // 2, y + bh + 4), (sx + bw // 2 - 9, y + bh + 18), (sx + bw // 2 + 9, y + bh + 18)], fill=AMBER)
    d.text(((sx + vx + bw) // 2, ly + 30), "repair loop: failing tests, regressions, surviving mutants, spec gaps",
           font=SANS(24), fill=AMBER, anchor="mm")
    d.text((W // 2, 220), "The model proposes  —  execution decides", font=SEMI(44), fill=WHITE, anchor="mm")


def draw_terminal(img, d, sc, t, dur):
    """Replay a real captured session: type the command, then stream the output lines."""
    key = sc.get("capture")
    lines = sc.get("lines") or CAP[key]["output"].splitlines()
    box = (40, 128, W - 40, 880)
    panel(d, box, sc.get("panel_title", "Windows PowerShell  —  ~\\task-factory"))
    f = MONO(21)
    lh = 27
    x0, y0 = box[0] + 24, box[1] + 58
    rows = (box[3] - y0 - 10) // lh
    max_w = box[2] - x0 - 20
    prompt = "PS ~\\task-factory> "
    view: list[tuple[str, str]] = []
    if key:
        cmd = CAP[key]["command"]
        chars = len(cmd) if t >= 1.0 else int(len(cmd) * t)
        n = min(len(lines), int((t - 1.3) * sc.get("lps", 14))) if t > 1.3 else 0
        view.append(("prompt", cmd[:chars] + ("█" if chars < len(cmd) else "")))
    else:
        chars = 0
        n = min(len(lines), int(t * sc.get("lps", 6)) + 1)
    if sc.get("no_scroll"):
        n = min(n, rows - 1 - len(view))
    view += [("out", ln) for ln in lines[:n]]
    if sc.get("no_scroll") and n < len(lines) and n == rows - 2:
        view.append(("out", f"   … ({len(lines)} lines of output)"))
    if len(view) > rows:
        view = view[-rows:]
    y = y0
    for kind, text in view:
        if kind == "prompt":
            d.text((x0, y), prompt, font=f, fill=GREEN)
            px = x0 + f.getlength(prompt)
            d.text((px, y), clip(text, f, max_w - (px - x0)), font=f, fill=WHITE)
        else:
            d.text((x0, y), clip(text, f, max_w), font=f, fill=line_color(text))
        y += lh
    return (chars, n)


def draw_candidates(img, d, sc, t, dur):
    cands = sorted(CANDS["candidates"], key=lambda c: c["selection_rank"])
    box = (40, 128, 1240, 880)
    panel(d, box, "evidence/candidates.json  —  ideation round 1", dots=False)
    hdr = ["#", "candidate", "category", "difficulty", "novel", "selected"]
    cols = [70, 110, 600, 860, 1010, 1110]
    y = box[1] + 64
    for c, h in zip(cols, hdr):
        d.text((c, y), h, font=SEMI(21), fill=DIM)
    y += 40
    for c in cands:
        sel = c["selected"]
        color = WHITE if sel else FG
        vals = [str(c["selection_rank"]), c["slug"], c["category"], c["difficulty"], "yes" if c["novel"] else "NO",
                "selected" if sel else "backup"]
        for i, (x, v) in enumerate(zip(cols, vals)):
            fc = GREEN if (i == 5 and sel) or (i == 4 and c["novel"]) else (DIM if i == 5 else color)
            d.text((x, y), clip(v, MONO(20), 470 if i == 1 else 240), font=MONO(20), fill=fc)
        y += 50
    rx = 1290
    d.text((rx, 160), "Novelty proof", font=SEMI(34), fill=WHITE)
    bullets = [
        "Each candidate declares its new public symbols (top-level names, class members, parameters).",
        "AST index of 8.5.1 AND upstream main (28 newer commits): every symbol must be absent from both.",
        "Upstream-only features such as Parameter.spec or CliRunner.invoke(context_settings=) are caught.",
        f"{CANDS['novel']}/{CANDS['proposed']} candidates novel; one per category selected, rest kept as backups.",
    ]
    y = 225
    for b in bullets:
        for i, ln in enumerate(wrap(b, SANS(25), 560)):
            d.text((rx + (0 if i else 0), y), ("•  " if i == 0 else "    ") + ln, font=SANS(25), fill=FG)
            y += 36
        y += 18


def draw_gates(img, d, sc, t, dur):
    gates = [
        ("G1", "Structure", "edits apply to pristine base files, library code changes, compiles, new test module"),
        ("G2", "Validation matrix", "packaged grader on base (nop) and base + solution (oracle): derive fail_to_pass and "
                                   "pass_to_pass; zero regressions; at least 6 discriminating tests"),
        ("G3", "Stability", "final configuration graded again: nop must be 0.0 and oracle 1.0 on every run"),
        ("G4", "Spec/test alignment", "every asserted string is quoted in instruction.md; new symbols named; no leakage; "
                                      "platform-neutral test ids"),
        ("G5", "Mutation testing", "hunk reverts + 11 AST operators on the solution; >= 70% killed; equivalent mutants "
                                   "filtered"),
        ("G6", "Review", "Claude reviewer with Harbor-rubric criteria; blocking failures go back to repair"),
    ]
    y = 160
    for code, name, desc in gates:
        d.rounded_rectangle((120, y, W - 120, y + 104), radius=14, fill=PANEL, outline=BORDER, width=2)
        d.rounded_rectangle((140, y + 22, 220, y + 82), radius=10, fill=ACCENT)
        d.text((180, y + 52), code, font=BOLD(30), fill=BG, anchor="mm")
        d.text((250, y + 18), name, font=SEMI(30), fill=WHITE)
        d.text((250, y + 60), clip(desc, SANS(23), W - 400), font=SANS(23), fill=FG)
        y += 120


def draw_file(d, box, title, lines, fsize=20, wrap_w=None):
    panel(d, box, title, dots=False)
    f = MONO(fsize)
    lh = int(fsize * 1.32)
    x0, y = box[0] + 18, box[1] + 58
    max_w = box[2] - x0 - 16
    out = []
    for ln in lines:
        if wrap_w and f.getlength(ln) > max_w:
            out += wrap(ln, f, max_w) or [""]
        else:
            out.append(ln)
    for ln in out:
        if y + lh > box[3] - 8:
            break
        color = FG
        s = ln.strip()
        if s.startswith("#") and not s.startswith("#!"):
            color = ACCENT if s.startswith("# ") or s.startswith("## ") else DIM
        elif s.startswith("[") and s.endswith("]"):
            color = PURPLE
        elif s.startswith(("RUN", "FROM", "ARG", "WORKDIR", "ENV")):
            color = CYAN
        elif "base_commit" in s or "/feature_tests/" in s:
            color = GREEN
        lf = mono_for(ln, fsize)
        d.text((x0, y), clip(ln, lf, max_w), font=lf, fill=color)
        y += lh


def draw_instruction(img, d, sc, t, dur):
    task = TASKS / "option-file-envvar-secrets"
    lines = (task / "instruction.md").read_text(encoding="utf-8").splitlines()
    draw_file(d, (40, 128, W - 40, 880), f"tasks/click-8.5.1/{task.name}/instruction.md  —  the only file the agent sees",
              lines, fsize=21, wrap_w=True)


def draw_anatomy(img, d, sc, t, dur):
    task = TASKS / "option-file-envvar-secrets"
    toml = (task / "task.toml").read_text(encoding="utf-8").splitlines()
    meta = [l for l in toml if l.split(" = ")[0] in ("[task]", "name", "version", "authors", "[metadata]", "base_commit",
                                                    "base_ref", "repo", "license", "category", "difficulty",
                                                    "fail_to_pass_count", "pass_to_pass_count", "mutation_score",
                                                    "[verifier]", "environment_mode", "[environment]", "os")
            or l.startswith("[")]
    docker = [l for l in (task / "environment" / "Dockerfile").read_text(encoding="utf-8").splitlines()
              if l and not l.startswith("#")]
    f2p = json.loads((task / "tests" / "fail_to_pass.json").read_text(encoding="utf-8"))
    right = tree_lines(task) + ["", f"tests/fail_to_pass.json  ({len(f2p)} ids)"] + \
        [f"  {x.split('::', 1)[1]}" for x in f2p[:4]] + ["  ..."]
    draw_file(d, (40, 128, 640, 880), "task.toml", meta, fsize=17)
    draw_file(d, (660, 128, 1260, 880), "environment/Dockerfile", docker, fsize=17)
    draw_file(d, (1280, 128, W - 40, 880), "package layout", right, fsize=17)


def draw_tasks(img, d, sc, t, dur):
    hdr = ["task", "what the agent must build", "category", "fail_to_pass", "mutants", "Harbor nop / oracle"]
    cols = [70, 560, 1130, 1380, 1560, 1700]
    d.rounded_rectangle((40, 140, W - 40, 860), radius=16, fill=PANEL, outline=BORDER, width=2)
    y = 175
    for c, h in zip(cols, hdr):
        d.text((c, y), h, font=SEMI(22), fill=DIM)
    y += 55
    for e in LEDGER:
        h = HARBOR.get(e["slug"], {})
        vals = [e["slug"], SHORT[e["slug"]], e["category"], str(e["f2p"]), e["mutants"],
                f"{h.get('nop_reward')} / {h.get('oracle_reward')}"]
        for i, (x, v) in enumerate(zip(cols, vals)):
            fnt = MONO(21) if i in (0, 3, 4, 5) else SANS(23)
            color = GREEN if i == 5 else (WHITE if i == 0 else FG)
            width = (cols[i + 1] - x - 24) if i + 1 < len(cols) else 200
            for j, ln in enumerate(wrap(v, fnt, width)[:2] if i == 1 else [clip(v, fnt, width)]):
                d.text((x, y + 32 * j), ln, font=fnt, fill=color)
        y += 110


def draw_image(img, d, sc, t, dur):
    shot = Image.open(SHOTS / sc["image"]).convert("RGB")
    max_w, max_h = W - 140, sc.get("max_h", 700)
    scale = min(max_w / shot.width, max_h / shot.height, sc.get("max_scale", 1.25))
    shot = shot.resize((int(shot.width * scale), int(shot.height * scale)), Image.LANCZOS)
    bx0 = (W - shot.width) // 2 - 10
    by0 = sc.get("top", 140)
    box = (bx0, by0, bx0 + shot.width + 20, by0 + shot.height + 62)
    panel(d, box, sc.get("url", ""), dots=True)
    img.paste(shot, (bx0 + 10, by0 + 50))
    if sc.get("extra"):
        sc["extra"](img, d, box)


def harbor_table(img, d, box):
    y = box[3] + 22
    d.rounded_rectangle((300, y, W - 300, y + 200), radius=14, fill=PANEL, outline=BORDER, width=2)
    d.text((330, y + 14), "evidence/harbor_validation.json  (imported with taskfactory ci-evidence)", font=SANS(20),
           fill=DIM)
    yy = y + 50
    for task, r in sorted(HARBOR.items()):
        d.text((340, yy), task, font=MONO(21), fill=WHITE)
        d.text((1000, yy), f"nop {r['nop_reward']}   oracle {r['oracle_reward']}   passed", font=MONO(21), fill=GREEN)
        yy += 29


def draw_quality(img, d, sc, t, dur):
    shot = Image.open(SHOTS / "crop_readme_results.png").convert("RGB")
    target_h = 880 - 178 - 10
    shot = shot.resize((int(shot.width * target_h / shot.height), target_h), Image.LANCZOS)
    panel(d, (40, 128, 60 + shot.width, 880), "github.com/psp2535/Innodata_CodePulse  —  README", dots=True)
    img.paste(shot, (50, 178))
    x = 60 + shot.width + 70
    killed = sum(int(e["mutants"].split("/")[0]) for e in LEDGER)
    total = sum(int(e["mutants"].split("/")[1]) for e in LEDGER)
    eq = sum(json.loads((EV / "tasks" / e["slug"] / "mutation.json").read_text())["equivalent_filtered"] for e in LEDGER)
    replay = json.loads((EV / "replay_reproduction.json").read_text(encoding="utf-8"))
    stats = [
        (f"{killed} / {total}", f"non-equivalent mutants of the reference solutions killed ({eq} equivalent filtered)"),
        (f"{replay['byte_identical']} / {replay['task_files_compared']}",
         f"task files byte-identical after an offline replay ({replay['replayed_calls']} recorded calls, $0, no API key)"),
        ("25 / 25", "specification compliance checks per task, incl. Harbor's TaskConfig model"),
        ("5 / 5", "tasks with Harbor nop = 0.0 and oracle = 1.0 (GitHub Actions, Linux + Docker)"),
    ]
    y = 175
    for big, small in stats:
        d.text((x, y), big, font=BOLD(58), fill=GREEN)
        yy = y + 78
        for ln in wrap(small, SANS(25), W - x - 60):
            d.text((x, yy), ln, font=SANS(25), fill=FG)
            yy += 34
        y = yy + 30


def draw_closing(img, d, sc, t, dur):
    d.text((W // 2, 230), "github.com/psp2535/Innodata_CodePulse", font=MONOB(52), fill=ACCENT, anchor="mm")
    items = [("taskfactory/", "the pipeline (prepare · ideate · synthesize · validate · package · harbor)"),
             ("tasks/click-8.5.1/", "five validated Harbor task packages"),
             ("evidence/REPORT.md", "validation evidence: matrix, mutation, repairs, calibration, CI"),
             ("docs/TECHNICAL.md", "design decisions, assumptions, models, variation strategy"),
             ("python -m taskfactory --llm replay run", "reproduce everything offline")]
    y = 340
    for a, b in items:
        d.text((360, y), a, font=MONO(28), fill=WHITE)
        d.text((1010, y + 2), b, font=SANS(26), fill=FG)
        y += 72
    d.text((W // 2, 760), "Team CodePulse  —  thank you!", font=SEMI(44), fill=WHITE, anchor="mm")


# ---------------------------------------------------------------------------
# the script
# ---------------------------------------------------------------------------
SCENES = [
    dict(step="Intro", title="Click Task Factory", draw=draw_title, header=False, sentences=[
        S("Hi, we are Team CodePulse, and this is the Click Task Factory, our submission for Track 1 of the Innodata AI Hackathon."),
        S("It is an automated pipeline that turns a pinned release of the click library into validated Harbor tasks "
          "for evaluating AI coding agents."),
    ]),
    dict(step="Overview", title="Pipeline", draw=draw_pipeline, sentences=[
        S("Our guiding principle: the model proposes, and execution decides."),
        S("Claude Opus 5.5 proposes features and writes the specification, the reference patch and the hidden tests.",
          "Claude Opus five point five proposes features and writes the specification, the reference patch and the hidden tests."),
        S("Every property a task must have is then checked by actually running it, and every failure goes back to the "
          "model as a concrete repair instruction."),
    ]),
    dict(step="Step 1", title="Prepare: verified base commit, green baseline", draw=draw_terminal, capture="prepare",
         sentences=[
             S("Step one is prepare."),
             S("The factory clones click, verifies that release tag 8.5.1 resolves to the recorded 40-character commit, "
               "and records that upstream main is 28 commits ahead.",
               "The factory clones click, verifies that release tag eight point five point one resolves to the recorded "
               "forty character commit, and records that upstream main is twenty-eight commits ahead."),
             S("It then runs the full test suite through the same grader that ships inside every task: all 2,356 tests "
               "pass, so the base commit is green.",
               "It then runs the full test suite through the same grader that ships inside every task. All two thousand "
               "three hundred and fifty-six tests pass, so the base commit is green."),
         ]),
    dict(step="Step 2", title="Ideate (replayed from recorded model calls)", draw=draw_terminal, capture="ideate",
         no_scroll=True, sentences=[
             S("Step two is ideation: the model proposes twelve candidate features across eight behaviour categories."),
             S("This run is replayed from the recorded responses, so it needs no API key and costs nothing."),
         ]),
    dict(step="Step 2", title="Novelty gates and diversity selection", draw=draw_candidates, sentences=[
        S("Each candidate declares the new public symbols it would add."),
        S("An abstract syntax tree index of the base commit and of upstream main proves that none of them already exists."),
        S("A max-min diversity selection then picks one task per behaviour category; the others stay as backups."),
    ]),
    dict(step="Quality", title="The factory is tested too", draw=draw_terminal, capture="unittests", sentences=[
        S("The factory itself is unit tested: the reward rules, the edit engine, the mutation operators, the novelty "
          "index and the diversity selection."),
        S("All twenty-four tests pass in under a second."),
    ]),
    dict(step="Step 3", title="Build: synthesize, validate, repair (recorded log)", draw=draw_terminal, capture=None,
         panel_title="evidence/logs/build.log  —  recorded generation run", lines=build_log_lines(), lps=5, sentences=[
             S("Step three is the build, shown here from the recorded log."),
             S("For the file environment variable task, the first reference solution broke six existing tests, so the "
               "matrix gate failed and the failures went back to the model."),
             S("The next attempt asserted an error message the specification did not state, and the alignment gate caught it."),
             S("The third attempt passed every gate and was accepted with thirty-eight discriminating tests."),
         ]),
    dict(step="Step 3", title="Six executed gates per task", draw=draw_gates, sentences=[
        S("Every task must pass six gates."),
        S("Structure; the validation matrix with no-op and oracle runs; a stability rerun; spec and test alignment; "
          "mutation testing of the reference solution; and a reviewer based on Harbor's quality rubric."),
    ]),
    dict(step="Output", title="A task package: the specification", draw=draw_instruction, sentences=[
        S("Each accepted task is a standard Harbor package."),
        S("The instruction file is the only thing the agent sees. It reads like a real feature request, with numbered "
          "rules, exact error messages and compatibility requirements."),
    ]),
    dict(step="Output", title="A task package: metadata, environment, tests", draw=draw_anatomy, sentences=[
        S("task.toml records the forty-character base commit, the repository and the licence.",
          "Task dot toml records the forty character base commit, the repository and the licence."),
        S("The Dockerfile fetches exactly that commit with depth one, so the agent cannot read later history."),
        S("The solution is a git patch, and the tests folder holds the hidden tests, the fail-to-pass and pass-to-pass "
          "lists, and the grader."),
    ]),
    dict(step="Output", title="Five substantively different tasks", draw=draw_tasks, sentences=[
        S("We produced five substantively different tasks, each from a different behaviour category:"),
        S("secrets read from files named by environment variables, a limit on prompt attempts, a duration parameter "
          "type, grouped help sections, and unique-prefix subcommands."),
    ]),
    dict(step="Validation", title="Specification compliance audit", draw=draw_terminal, capture="check", sentences=[
        S("A compliance audit checks every package against the hackathon specification, including Harbor's own task "
          "configuration model."),
        S("All five tasks pass all twenty-five checks."),
    ]),
    dict(step="Validation", title="Official matrix on GitHub Actions (Linux + Docker)", draw=draw_image,
         image="crop_run_summary.png", url=CI_RUN["url"].replace("https://", ""), max_h=700, sentences=[
             S("Now the official validation matrix."),
             S("On every push our GitHub Actions workflow runs the unit tests, verifies the packages on Linux, and then "
               "runs Harbor inside Docker."),
             S("All three jobs are green."),
         ]),
    dict(step="Validation", title="harbor run -a nop  →  0.0     harbor run -a oracle  →  1.0", draw=draw_image,
         image="crop_run_harbor.png", url=CI_RUN["url"].replace("https://", "") + "  —  annotations", max_h=430,
         max_scale=1.0, top=130, extra=harbor_table, sentences=[
             S("For every task, harbor run with the no-op agent scores 0.0, and with the oracle agent it scores 1.0, "
               "exactly as the specification requires.",
               "For every task, harbor run with the no-op agent scores zero point zero, and with the oracle agent it "
               "scores one point zero, exactly as the specification requires."),
             S("The results are imported back into our evidence folder."),
         ]),
    dict(step="Results", title="Test strength and reproducibility", draw=draw_quality, sentences=[
        S("The hidden tests kill 158 of 160 non-equivalent mutants of the reference solutions.",
          "The hidden tests kill one hundred and fifty-eight of one hundred and sixty non-equivalent mutants of the "
          "reference solutions."),
        S("And because every model call is recorded, an offline replay rebuilt all five tasks byte for byte, with no "
          "API key and zero cost."),
    ]),
    dict(step="Thanks", title="Everything is in the repository", draw=draw_closing, sentences=[
        S("Everything is in our public repository: the pipeline, the five tasks, the evidence report and the technical "
          "document."),
        S("Thank you for watching."),
    ]),
]


# ---------------------------------------------------------------------------
# narration (Windows WinRT speech synthesis, offline)
# ---------------------------------------------------------------------------
# WinRT (Windows.Media.SpeechSynthesis) exposes every installed OneCore voice, including
# the en-IN voices Microsoft Ravi (male) and Microsoft Heera (female), which the older
# System.Speech API does not list.  Choose with --voice "Microsoft Ravi" (default).
PS_TTS = r"""
param([string]$JsonPath, [string]$OutDir, [string]$Voice)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [type]$t) { $task = $asTaskGeneric.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
[Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.DataReader,Windows.Storage.Streams,ContentType=WindowsRuntime] | Out-Null
$synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$v = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object { $_.DisplayName -eq $Voice } | Select-Object -First 1
if (-not $v) { throw "voice not installed: $Voice" }
$synth.Voice = $v
$items = Get-Content $JsonPath -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($it in $items) {
  $path = Join-Path $OutDir ($it.id + ".wav")
  if (-not (Test-Path $path)) {
    $stream = Await ($synth.SynthesizeTextToStreamAsync($it.text)) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
    $reader = New-Object Windows.Storage.Streams.DataReader($stream.GetInputStreamAt(0))
    $n = Await ($reader.LoadAsync([uint32]$stream.Size)) ([uint32])
    $bytes = New-Object byte[] $n
    $reader.ReadBytes($bytes)
    [System.IO.File]::WriteAllBytes($path, $bytes)
  }
}
"""


def synthesize() -> dict[str, Path]:
    AUDIO.mkdir(parents=True, exist_ok=True)
    items = []
    for si, sc in enumerate(SCENES):
        for i, (_, say) in enumerate(sc["sentences"]):
            hid = hashlib.sha1(f"{VOICE}|{say}".encode()).hexdigest()[:10]
            items.append({"id": f"s{si:02d}_{i}_{hid}", "text": say})
    (BUILD / "tts.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    (BUILD / "tts.ps1").write_text(PS_TTS, encoding="utf-8")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(BUILD / "tts.ps1"),
                    str(BUILD / "tts.json"), str(AUDIO), VOICE], check=True)
    return {it["id"]: AUDIO / f"{it['id']}.wav" for it in items}


def wav_info(path: Path) -> tuple[int, int, int, bytes]:
    with wave.open(str(path), "rb") as w:
        return w.getframerate(), w.getsampwidth(), w.getnchannels(), w.readframes(w.getnframes())


# ---------------------------------------------------------------------------
# timeline, frames, audio, encode
# ---------------------------------------------------------------------------
LEAD, GAP, TAIL = 0.6, 0.35, 0.9


def chrome(img, d, sc, si, t_global, total):
    if sc.get("header", True):
        d.text((48, 26), f"{sc['step'].upper()}", font=SEMI(20), fill=ACCENT)
        d.text((48, 52), sc["title"], font=SEMI(38), fill=WHITE)
    d.text((W - 48, 30), "Team CodePulse", font=SEMI(22), fill=FG, anchor="ra")
    d.text((W - 48, 60), "Innodata AI Hackathon · Track 1", font=SANS(18), fill=DIM, anchor="ra")
    d.rectangle((0, 0, int(W * t_global / total), 5), fill=ACCENT)
    d.text((W - 48, H - 30), f"{si + 1} / {len(SCENES)}", font=SANS(18), fill=DIM, anchor="ra")


def subtitle(d, text: str):
    f = SANS(30)
    lines = wrap(text, f, 1640)[:3]
    h = 24 + 42 * len(lines)
    y0 = 1040 - h
    d.rounded_rectangle((120, y0, W - 120, 1040), radius=16, fill=(0, 0, 0), outline=BORDER, width=1)
    for i, ln in enumerate(lines):
        d.text((W // 2, y0 + 14 + 42 * i + 18), ln, font=f, fill=WHITE, anchor="mm")


def preview() -> int:
    """One still per scene (end state, first subtitle) for checking the layout."""
    out = BUILD / "preview"
    out.mkdir(parents=True, exist_ok=True)
    for si, sc in enumerate(SCENES):
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        sc["draw"](img, d, sc, 60.0, 60.0)
        chrome(img, d, sc, si, si + 1, len(SCENES))
        subtitle(d, sc["sentences"][-1][0])
        img.save(out / f"s{si:02d}.png")
    print(f"wrote {len(SCENES)} preview stills to {out}")
    return 0


def main() -> int:
    if "--preview" in sys.argv:
        return preview()
    ff = shutil.which("ffmpeg")
    if not ff:
        import imageio_ffmpeg

        ff = imageio_ffmpeg.get_ffmpeg_exe()
    wavs = synthesize()
    rate, width, chans, _ = wav_info(next(iter(wavs.values())))
    bytes_per_sec = rate * width * chans

    # timeline
    timeline = []  # (scene_idx, start, dur, [(sent_start, sent_end, sub)], [wav bytes at offsets])
    t0 = 0.0
    audio = bytearray()
    for si, sc in enumerate(SCENES):
        cursor = LEAD
        sents, pieces = [], []
        for i, (sub, say) in enumerate(sc["sentences"]):
            hid = hashlib.sha1(f"{VOICE}|{say}".encode()).hexdigest()[:10]
            r, w_, c, data = wav_info(wavs[f"s{si:02d}_{i}_{hid}"])
            assert (r, w_, c) == (rate, width, chans)
            dur = len(data) / bytes_per_sec
            sents.append((cursor, cursor + dur, sub))
            pieces.append((cursor, data))
            cursor += dur + GAP
        dur = cursor - GAP + TAIL
        buf = bytearray(int(round(dur * rate)) * width * chans)
        for off, data in pieces:
            start = int(round(off * rate)) * width * chans
            buf[start:start + len(data)] = data
        audio += buf
        timeline.append((si, t0, dur, sents))
        t0 += dur
    total = t0
    with wave.open(str(BUILD / "narration.wav"), "wb") as w:
        w.setnchannels(chans)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(bytes(audio))

    # frames (rendered only when the visible state changes)
    if FRAMES.exists():
        shutil.rmtree(FRAMES)
    FRAMES.mkdir(parents=True)
    entries, last_key, last_file, last_start, n = [], None, None, 0.0, 0
    steps = int(total * FPS) + 1
    for k in range(steps):
        tg = k / FPS
        si, start, dur, sents = next((x for x in timeline if x[1] <= tg < x[1] + x[2]), timeline[-1])
        sc = SCENES[si]
        t = tg - start
        sub_i = next((i for i, (a, b, _) in enumerate(sents) if a <= t < b + GAP), None)
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        state = sc["draw"](img, d, sc, t, dur)
        key = (si, sub_i, state, int(tg * W / total) // 8)
        if key != last_key:
            chrome(img, d, sc, si, tg, total)
            if sub_i is not None:
                subtitle(d, sents[sub_i][2])
            if last_file is not None:
                entries.append((last_file, tg - last_start))
            n += 1
            last_file = FRAMES / f"f{n:05d}.png"
            img.save(last_file)
            last_key, last_start = key, tg
    entries.append((last_file, total - last_start))
    with open(BUILD / "frames.txt", "w", encoding="utf-8") as fh:
        for path, dur in entries:
            fh.write(f"file '{path.as_posix()}'\nduration {max(dur, 0.05):.3f}\n")
        fh.write(f"file '{entries[-1][0].as_posix()}'\n")
    print(f"{n} unique frames, {total:.1f}s")

    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(BUILD / "frames.txt"),
           "-i", str(BUILD / "narration.wav"), "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium",
           "-crf", "20", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000",  # broadcast loudness
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest", str(OUT)]
    subprocess.run(cmd, check=True)
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
