"""LLM access with record/replay.

Backends
--------
* ``anthropic``   - Anthropic Python SDK (Messages API, streaming, adaptive thinking,
                    structured JSON output via ``output_config.format``).
* ``claude-code`` - the Claude Code CLI in headless mode (``claude -p``) with all tools,
                    MCP servers and settings disabled and a JSON schema for the output.
* ``replay``      - recorded responses only: no network, no API key, deterministic.
* ``auto``        - replay when a recording exists, otherwise the configured live backend.

Every live response is written to ``llm_cache/<key>.json`` together with the prompt
hash, model, token usage and cost, so a judge can re-run the complete pipeline
offline and obtain exactly the same task packages.  Recordings are keyed by a stable
*call id* (stage + candidate slug + attempt) rather than by prompt bytes, because
prompts embed machine-dependent details (paths, timings) of earlier steps; a prompt
hash mismatch on replay is reported as drift instead of failing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field

from taskfactory.config import Config
from taskfactory.util import log, sha256, write_json

# USD per million tokens (input, output) for cost accounting of the SDK backend.
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.0, 40.0),
}


class LLMError(RuntimeError):
    pass


class ReplayMiss(LLMError):
    pass


@dataclass
class Usage:
    calls: int = 0
    live_calls: int = 0
    replayed_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0
    prompt_drift: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in self.__dict__.items()}


class LLMClient:
    def __init__(self, cfg: Config, backend: str | None = None):
        self.cfg = cfg
        self.backend = backend or cfg.llm.backend
        self.model = cfg.llm.model
        self.effort = cfg.llm.effort
        self.cache_dir = cfg.cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.usage = Usage()

    # ------------------------------------------------------------------
    def json(self, call_id: str, system: str, prompt: str, schema: dict,
             max_tokens: int = 64000) -> dict:
        """Return a JSON object matching ``schema`` for the given prompt."""
        prompt_hash = sha256(json.dumps([self.model, system, prompt, schema], sort_keys=True))
        path = self.cache_dir / f"{call_id}.json"
        self.usage.calls += 1

        if self.backend in ("replay", "auto") and path.exists():
            record = json.loads(path.read_text(encoding="utf-8"))
            if record.get("prompt_hash") != prompt_hash:
                self.usage.prompt_drift.append(call_id)
                log.debug("replay %s: prompt differs from recording (drift)", call_id)
            self.usage.replayed_calls += 1
            log.info("LLM %-38s replayed from %s", call_id, path.name)
            return record["response"]
        if self.backend == "replay":
            raise ReplayMiss(f"no recorded LLM response for {call_id} in {self.cache_dir}")

        live = self.cfg.llm.live_backend if self.backend == "auto" else self.backend
        started = time.time()
        if live == "anthropic":
            data, meta = self._call_anthropic(system, prompt, schema, max_tokens)
        elif live == "claude-code":
            data, meta = self._call_claude_code(system, prompt, schema)
        else:
            raise LLMError(f"unknown LLM backend {live!r}")
        meta["seconds"] = round(time.time() - started, 1)
        _check_required(data, schema)

        self.usage.live_calls += 1
        self.usage.input_tokens += meta.get("input_tokens", 0)
        self.usage.output_tokens += meta.get("output_tokens", 0)
        self.usage.cost_usd += meta.get("cost_usd", 0.0)
        self.usage.seconds += meta["seconds"]
        write_json(path, {
            "call_id": call_id,
            "backend": live,
            "model": self.model,
            "effort": self.effort,
            "prompt_hash": prompt_hash,
            "prompt_chars": len(prompt),
            "meta": meta,
            "response": data,
        })
        log.info("LLM %-38s %s %.0fs in=%s out=%s $%.3f", call_id, live, meta["seconds"],
                 meta.get("input_tokens"), meta.get("output_tokens"), meta.get("cost_usd", 0))
        return data

    # ------------------------------------------------------------------
    def _call_anthropic(self, system: str, prompt: str, schema: dict, max_tokens: int):
        import anthropic  # optional dependency, imported lazily

        client = anthropic.Anthropic()
        try:
            with client.beta.messages.stream(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                thinking={"type": "adaptive"},
                output_config={
                    "effort": self.effort,
                    "format": {"type": "json_schema", "schema": schema},
                },
                # Server-side refusal fallback: a declined request is re-run on a
                # fallback model inside the same call instead of failing the stage.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                message = stream.get_final_message()
        except anthropic.RateLimitError as exc:
            raise LLMError(f"rate limited: {exc}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError(f"connection error: {exc}") from exc

        if message.stop_reason == "refusal":
            raise LLMError(f"model refused: {getattr(message, 'stop_details', None)}")
        if message.stop_reason == "max_tokens":
            raise LLMError("response truncated at max_tokens")
        text = next((b.text for b in message.content if b.type == "text"), "")
        data = json.loads(text)
        u = message.usage
        in_tok = (u.input_tokens or 0) + (u.cache_read_input_tokens or 0) + (u.cache_creation_input_tokens or 0)
        price_in, price_out = PRICES.get(self.model, (0.0, 0.0))
        cost = in_tok / 1e6 * price_in + (u.output_tokens or 0) / 1e6 * price_out
        return data, {
            "input_tokens": in_tok,
            "output_tokens": u.output_tokens,
            "cost_usd": round(cost, 4),
            "served_by": message.model,
            "request_id": getattr(message, "_request_id", None),
        }

    def _call_claude_code(self, system: str, prompt: str, schema: dict):
        exe = shutil.which("claude") or shutil.which("claude.cmd")
        if not exe:
            raise LLMError("the `claude` CLI is not on PATH (install Claude Code or use --llm anthropic)")
        cmd = [
            exe, "-p",
            "--system-prompt", system,
            "--tools", "",
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--no-session-persistence",
            "--setting-sources", "",
            "--output-format", "json",
            "--json-schema", json.dumps(schema),
            "--model", self.model,
            "--effort", self.effort,
        ]
        env = dict(os.environ)
        env.setdefault("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1")
        last_error = ""
        for attempt in range(3):
            proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=3600, env=env)
            try:
                out = json.loads(proc.stdout)
            except json.JSONDecodeError:
                last_error = f"exit {proc.returncode}: {proc.stdout[-800:]} {proc.stderr[-800:]}"
                log.warning("claude -p returned non-JSON (attempt %d): %s", attempt + 1, last_error[:300])
                time.sleep(5 * (attempt + 1))
                continue
            if out.get("is_error"):
                last_error = str(out.get("result"))[:800]
                log.warning("claude -p error (attempt %d): %s", attempt + 1, last_error[:300])
                time.sleep(5 * (attempt + 1))
                continue
            data = out.get("structured_output")
            if data is None:
                data = json.loads(out.get("result") or "{}")
            usage = out.get("usage", {})
            in_tok = sum(usage.get(k, 0) or 0 for k in (
                "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            return data, {
                "input_tokens": in_tok,
                "output_tokens": usage.get("output_tokens", 0),
                "cost_usd": round(float(out.get("total_cost_usd") or 0.0), 4),
                "session_id": out.get("session_id"),
            }
        raise LLMError(f"claude -p failed after 3 attempts: {last_error}")


def _check_required(data: dict, schema: dict) -> None:
    if not isinstance(data, dict):
        raise LLMError("LLM response is not a JSON object")
    missing = [k for k in schema.get("required", []) if k not in data]
    if missing:
        raise LLMError(f"LLM response is missing required keys: {missing}")
