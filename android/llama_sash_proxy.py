"""Lightweight SASH-compatible adapter proxy between Lumine2/client and llama-server.

Exposes:
  GET  /health               - SASH-compatible server config + upstream health check
  POST /reset                - Clears in-memory episodic/recent history
  POST /v1/chat/completions  - Maintains SASH-style sliding/sawtooth history and forwards
                               normalized multimodal messages to llama-server.

Zero external dependencies (Python 3.10+ standard library only).
"""

from __future__ import annotations

import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Any


THOUGHT_START = "<|thought_start|>"
THOUGHT_END = "<|thought_end|>"
ACTION_START = "<|action_start|>"
ACTION_END = "<|action_end|>"


def normalize_content_for_llama(content: Any) -> Any:
    """Convert Lumine2 client image_url string format to standard OpenAI object format."""
    if not isinstance(content, list):
        return content
    normalized = []
    for part in content:
        if not isinstance(part, dict):
            normalized.append(part)
            continue
        part_copy = dict(part)
        if part_copy.get("type") == "image_url":
            img = part_copy.get("image_url")
            if isinstance(img, str):
                part_copy["image_url"] = {"url": img}
        normalized.append(part_copy)
    return normalized


def strip_image_for_history_meta(user_msg: dict[str, Any]) -> dict[str, Any]:
    """Build lightweight metadata entry for Lumine2 client's reasoning_context.history."""
    obs_idx = user_msg.get("observation_index")
    content = user_msg.get("content", [])
    meta_parts = []
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                meta_parts.append(part)
            elif isinstance(part, dict) and part.get("type") == "image_url":
                meta_parts.append({"type": "image_ref", "observation_index": obs_idx})
    meta: dict[str, Any] = {"role": "user", "content": meta_parts}
    if isinstance(obs_idx, int):
        meta["observation_index"] = obs_idx
    return meta


def ensure_action_end_tag(text: str) -> str:
    """Strip stray <think> wrappers and restore <|action_end|> when truncated at stop."""
    if not text:
        return text
    # Strip any stray Qwen3 <think>...</think> wrapper emitted by llama-server
    if "<|thought_start|>" in text:
        text = text[text.index("<|thought_start|>"):]
    elif "<|action_start|>" in text:
        text = text[text.index("<|action_start|>"):]
    elif text.startswith("<think>"):
        text = text.removeprefix("<think>").lstrip()
    if ACTION_START in text and ACTION_END not in text:
        return text + ACTION_END
    return text


class SashProxyState:
    """Single-session SASH-like context manager backed by stateless llama-server."""

    def __init__(
        self,
        *,
        upstream_url: str,
        reasoning: bool,
        reasoning_history_rounds: int,
        action_window_frames: int,
        force_thinking_steps: int,
        max_len: int,
        idle_reset_secs: float,
        temperature: float,
        top_p: float,
        upstream_timeout: float,
    ) -> None:
        self.upstream_url = upstream_url.rstrip("/")
        self.reasoning = reasoning
        self.reasoning_history_rounds = reasoning_history_rounds
        self.action_window_frames = action_window_frames
        self.force_thinking_steps = force_thinking_steps
        self.max_len = max_len
        self.idle_reset_secs = idle_reset_secs
        self.temperature = temperature
        self.top_p = top_p
        self.upstream_timeout = upstream_timeout

        self._busy_lock = threading.Lock()
        self._system_prompt: str | None = None
        self._last_activity: float = 0.0
        # Each entry is (llama_user_msg, meta_user_msg, assistant_msg)
        self._episodic: deque[tuple[dict, dict, dict]] = deque(
            maxlen=max(0, reasoning_history_rounds)
        )
        self._recent: deque[tuple[dict, dict, dict]] = deque(
            maxlen=max(1, action_window_frames)
        )
        self._steps_since_thought: int = 0
        self._total_turns: int = 0

    def reset(self, reason: str = "manual") -> None:
        self._system_prompt = None
        self._episodic.clear()
        self._recent.clear()
        self._steps_since_thought = 0
        self._last_activity = 0.0
        print(f"[proxy] session reset ({reason})", flush=True)

    def check_upstream_health(self) -> tuple[bool, str]:
        url = f"{self.upstream_url}/health"
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                return (200 <= resp.status < 300), body
        except Exception as exc:
            return False, str(exc)

    def health_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "status": "ok",
            "backend": "llama-server-sash-proxy",
            "upstream": self.upstream_url,
            "reasoning": self.reasoning,
            "force_thinking_steps": self.force_thinking_steps,
            "action_window_frames": self.action_window_frames,
            "max_len": self.max_len,
            "action_temperature": self.temperature,
            "action_top_p": self.top_p,
        }
        if self.reasoning:
            payload["reasoning_history_rounds"] = self.reasoning_history_rounds
            payload["reasoning_temperature"] = self.temperature
            payload["reasoning_top_p"] = self.top_p
        return payload

    def handle_chat_completion(self, req_body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if not self._busy_lock.acquire(blocking=False):
            return 409, {"error": {"message": "slot is busy", "type": "busy_error"}}
        try:
            return self._handle_locked(req_body)
        finally:
            self._busy_lock.release()

    def _handle_locked(self, req_body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        now = time.monotonic()
        if (
            self._last_activity > 0
            and self.idle_reset_secs > 0
            and (now - self._last_activity) > self.idle_reset_secs
        ):
            self.reset("idle_timeout")

        messages = req_body.get("messages")
        if not isinstance(messages, list) or not messages:
            return 400, {"error": {"message": "messages must be a non-empty list"}}

        system_content = None
        latest_user = None
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            if msg.get("role") == "system":
                system_content = msg.get("content", "")
            elif msg.get("role") == "user":
                latest_user = msg

        if latest_user is None:
            return 400, {"error": {"message": "no user message found"}}

        if system_content is not None and system_content != self._system_prompt:
            if self._system_prompt is not None:
                self.reset("system_prompt_changed")
            self._system_prompt = system_content

        llama_user_msg = {
            "role": "user",
            "content": normalize_content_for_llama(latest_user.get("content", [])),
        }
        meta_user_msg = strip_image_for_history_meta(latest_user)

        # Build multi-turn prompt: [system] + episodic + recent + current_user
        forward_messages: list[dict[str, Any]] = []
        if self._system_prompt is not None:
            forward_messages.append({"role": "system", "content": self._system_prompt})
        if self.reasoning:
            for u_msg, _, a_msg in self._episodic:
                forward_messages.append(u_msg)
                forward_messages.append(a_msg)
        for u_msg, _, a_msg in self._recent:
            forward_messages.append(u_msg)
            forward_messages.append(a_msg)
        forward_messages.append(llama_user_msg)

        # Decide whether to force a reasoning turn (on cold start or at sawtooth boundary)
        force_thought = (
            self.reasoning
            and not req_body.get("action_only")
            and (
                (len(self._episodic) == 0 and len(self._recent) == 0)
                or (
                    self.force_thinking_steps > 0
                    and self._steps_since_thought >= self.force_thinking_steps
                )
            )
        )
        if force_thought:
            forward_messages.append({"role": "assistant", "content": THOUGHT_START})

        # Snapshot reasoning context actually used for this step
        reasoning_context = None
        if self.reasoning and req_body.get("include_reasoning_context"):
            reasoning_context = {
                "history": [[m_u, a_m] for _, m_u, a_m in self._episodic],
                "episodic_rounds": len(self._episodic),
                "recent_frames": len(self._recent),
            }

        max_tokens = int(req_body.get("max_tokens") or req_body.get("max_completion_tokens") or 512)
        upstream_payload: dict[str, Any] = {
            "model": req_body.get("model", "Lumine2"),
            "messages": forward_messages,
            "max_tokens": max_tokens,
            "temperature": self.temperature,
            "top_p": self.top_p,
            "stream": False,
            "cache_prompt": True,
            "stop": [ACTION_END],
            "chat_template_kwargs": {"enable_thinking": False},
        }

        t0 = time.perf_counter()
        raw_bytes = json.dumps(upstream_payload, ensure_ascii=False).encode("utf-8")
        upstream_req = urllib.request.Request(
            f"{self.upstream_url}/v1/chat/completions",
            data=raw_bytes,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(upstream_req, timeout=self.upstream_timeout) as resp:
                resp_data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_text = exc.read().decode("utf-8", errors="replace")[:500]
            print(f"[proxy] upstream HTTP {exc.code}: {err_text}", flush=True)
            return exc.code, {"error": {"message": f"upstream HTTP {exc.code}: {err_text}"}}
        except Exception as exc:
            print(f"[proxy] upstream error: {exc}", flush=True)
            return 502, {"error": {"message": f"upstream connection failed: {exc}"}}

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self._last_activity = time.monotonic()
        self._total_turns += 1

        # Extract and normalize assistant reply
        try:
            choice0 = resp_data["choices"][0]
            msg0 = choice0["message"]
            content = (msg0.get("content") or "").strip()
            reasoning_content = (msg0.get("reasoning_content") or "").strip()
            if reasoning_content:
                if not content:
                    content = reasoning_content
                elif THOUGHT_START not in content and ACTION_START not in reasoning_content:
                    content = f"{THOUGHT_START}{reasoning_content}{THOUGHT_END}{content}"
                else:
                    content = reasoning_content + content
            if force_thought and THOUGHT_START not in content and THOUGHT_END in content:
                content = THOUGHT_START + content
            content = ensure_action_end_tag(content.strip())
            if ACTION_END in content:
                content = content.split(ACTION_END, 1)[0] + ACTION_END
            msg0["content"] = content
            msg0.pop("reasoning_content", None)
        except Exception as exc:
            return 502, {"error": {"message": f"invalid upstream response: {exc}"}}

        assistant_msg = {"role": "assistant", "content": content}
        has_thought = THOUGHT_START in content.partition(ACTION_START)[0]
        valid_action = ACTION_START in content and ACTION_END in content

        if valid_action:
            if self.reasoning:
                if has_thought:
                    if self.reasoning_history_rounds > 0:
                        self._episodic.append((llama_user_msg, meta_user_msg, assistant_msg))
                    self._recent.clear()
                    self._steps_since_thought = 0
                else:
                    # True sawtooth: never slide _recent (which breaks llama-server prefix KV cache);
                    # once _recent reaches capacity, next turn forces a thought & resets _recent.
                    if len(self._recent) >= self.action_window_frames:
                        self._recent.clear()
                    self._recent.append((llama_user_msg, meta_user_msg, assistant_msg))
                    self._steps_since_thought += 1
            else:
                if len(self._recent) >= self.action_window_frames:
                    self._recent.clear()
                self._recent.append((llama_user_msg, meta_user_msg, assistant_msg))

        if reasoning_context is not None:
            resp_data["reasoning_context"] = reasoning_context

        preview = content.replace("\n", " ")[:120]
        print(
            f"[proxy] turn={self._total_turns} {elapsed_ms:.0f}ms "
            f"ep={len(self._episodic)} rec={len(self._recent)} "
            f"thought={'Y' if has_thought else 'N'} | {preview}",
            flush=True,
        )
        return 200, resp_data


def make_handler(state: SashProxyState):
    class ProxyHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Suppress verbose default access logs; proxy logs per-turn summary instead.
            return

        def _send_json(self, status: int, data: dict[str, Any]) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0].rstrip("/")
            if path == "/health":
                ok, detail = state.check_upstream_health()
                if not ok:
                    self._send_json(
                        503,
                        {
                            "status": "upstream_unavailable",
                            "upstream": state.upstream_url,
                            "detail": detail,
                        },
                    )
                    return
                self._send_json(200, state.health_payload())
                return
            self._send_json(404, {"error": f"unknown GET route: {self.path}"})

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0].rstrip("/")
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            if path == "/reset":
                state.reset("client_post_reset")
                self._send_json(200, {"status": "ok"})
                return
            if path in ("/v1/chat/completions", "/chat/completions"):
                try:
                    req_body = json.loads(raw.decode("utf-8"))
                except Exception as exc:
                    self._send_json(400, {"error": {"message": f"invalid JSON: {exc}"}})
                    return
                status, resp_body = state.handle_chat_completion(req_body)
                self._send_json(status, resp_body)
                return
            self._send_json(404, {"error": f"unknown POST route: {self.path}"})

    return ProxyHandler


def main() -> None:
    parser = argparse.ArgumentParser(
        description="SASH-compatible adapter proxy for Lumine2/client -> llama-server"
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PROXY_PORT", "18882")),
        help="Bind port (default: 18882)",
    )
    parser.add_argument(
        "--upstream",
        default=os.environ.get("LLAMA_UPSTREAM_URL", "http://127.0.0.1:18881"),
        help="llama-server base URL (default: http://127.0.0.1:18881)",
    )
    parser.add_argument(
        "--no-reasoning",
        action="store_true",
        help="Run in Instant (action-only) mode instead of Adaptive Thinking mode",
    )
    parser.add_argument("--reasoning-history-rounds", type=int, default=4)
    parser.add_argument("--action-window-frames", type=int, default=10)
    parser.add_argument("--force-thinking-steps", type=int, default=10)
    parser.add_argument("--max-len", type=int, default=65536)
    parser.add_argument("--idle-reset-secs", type=float, default=3600.0)
    parser.add_argument("--temperature", type=float, default=1.0)
    parser.add_argument("--top-p", type=float, default=0.95)
    parser.add_argument("--upstream-timeout", type=float, default=60.0)
    args = parser.parse_args()

    state = SashProxyState(
        upstream_url=args.upstream,
        reasoning=not args.no_reasoning,
        reasoning_history_rounds=args.reasoning_history_rounds,
        action_window_frames=args.action_window_frames,
        force_thinking_steps=args.force_thinking_steps,
        max_len=args.max_len,
        idle_reset_secs=args.idle_reset_secs,
        temperature=args.temperature,
        top_p=args.top_p,
        upstream_timeout=args.upstream_timeout,
    )
    server = ThreadingHTTPServer((args.host, args.port), make_handler(state))
    mode = "Adaptive Thinking" if state.reasoning else "Instant"
    print(
        f"[proxy] Lumine2 SASH proxy listening on http://{args.host}:{args.port} "
        f"-> upstream {args.upstream} (mode={mode}, ep={args.reasoning_history_rounds}, "
        f"rec={args.action_window_frames})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[proxy] shutting down...", flush=True)
        server.server_close()


if __name__ == "__main__":
    main()
