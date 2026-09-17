"""Background task runner: one persistent Claude Agent SDK session with a
Playwright browser (MCP), files and shell.

The voice loop calls `submit()` and returns to the conversation immediately.
When the agent finishes, `on_done` is awaited with the completed Task so the
voice loop can speak the result.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import os
import sys
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
)

from .prompts import task_instructions

log = logging.getLogger("jarvis.tasks")

ROOT = Path(__file__).resolve().parent.parent
BROWSER_PROFILE = ROOT / "browser-profile"   # persistent, logged-in Chromium profile
TASK_LOGS = ROOT / "tasks"

# The Claude Code session keeps every page snapshot it has ever seen, so context (and
# cost per turn) only grows. Once the average context per turn passes this, start a
# fresh session seeded with a summary of the last few tasks.
RECYCLE_AT_TOKENS = int(os.getenv("JARVIS_TASK_RECYCLE_TOKENS", "90000"))
RECENT_TASKS_KEPT = 6


@dataclass
class Task:
    id: int
    description: str
    status: str = "queued"          # queued | running | done | failed
    result: str = ""
    started_at: float | None = None
    finished_at: float | None = None
    steps: list[str] = field(default_factory=list)

    @property
    def elapsed(self) -> float:
        end = self.finished_at or time.monotonic()
        return end - (self.started_at or end)


def _playwright_mcp() -> dict:
    args = ["-y", "@playwright/mcp@latest", "--user-data-dir", str(BROWSER_PROFILE)]
    # On Windows, npx is a .cmd shim and must be launched through cmd.exe.
    if sys.platform == "win32":
        return {"type": "stdio", "command": "cmd", "args": ["/c", "npx", *args]}
    return {"type": "stdio", "command": "npx", "args": args}


class TaskRunner:
    """Runs on its own thread + event loop so the Claude subprocess (spawn,
    stdout parsing, MCP traffic) never blocks the voice pipeline's loop."""

    def __init__(self, on_done: Callable[[Task], Awaitable[None]]) -> None:
        self._on_done = on_done
        self._client: ClaudeSDKClient | None = None
        self._ids = itertools.count(1)
        self._tasks: dict[int, Task] = {}
        self._main_loop: asyncio.AbstractEventLoop | None = None
        self._recent: list[str] = []          # one-line summaries carried into a recycled session
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="jarvis-tasks", daemon=True)
        self._lock: asyncio.Lock | None = None   # created on the runner loop

    # -- lifecycle -----------------------------------------------------------

    async def start(self) -> None:
        self._main_loop = asyncio.get_running_loop()
        self._thread.start()
        await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(self._start_inner(), self._loop))

    async def _start_inner(self) -> None:
        self._lock = asyncio.Lock()          # the SDK session handles one turn at a time
        BROWSER_PROFILE.mkdir(exist_ok=True)
        TASK_LOGS.mkdir(exist_ok=True)
        await self._connect()

    def _system_prompt(self) -> str:
        prompt = task_instructions()
        if self._recent:
            prompt += '\n\nRECENT TASKS (earlier this session, for context)\n' + '\n'.join(self._recent) + '\n'
        return prompt

    async def _connect(self) -> None:
        options = ClaudeAgentOptions(
            model=os.getenv("JARVIS_TASK_MODEL", "claude-sonnet-5"),
            system_prompt=self._system_prompt(),
            cwd=str(ROOT),
            mcp_servers={"playwright": _playwright_mcp()},
            strict_mcp_config=True,
            # Pre-approved tools. Anything else would block waiting for a
            # permission prompt nobody can answer over voice.
            allowed_tools=[
                "Read", "Write", "Edit", "Glob", "Grep", "Bash",
                "WebSearch", "WebFetch", "mcp__playwright",
            ],
            permission_mode="acceptEdits",
            max_turns=40,
            max_budget_usd=float(os.getenv("JARVIS_TASK_BUDGET_USD", "2.0")),
            # Claude Code CLI chatter (e.g. the "connectors are disabled" notice)
            # goes to our debug log instead of the terminal.
            stderr=lambda line: log.debug("claude-cli: %s", line.rstrip()),
        )
        self._client = ClaudeSDKClient(options=options)
        await self._client.connect()
        log.info("task runner connected (browser profile: %s)", BROWSER_PROFILE)

    async def _recycle(self, reason: str) -> None:
        """Replace the Claude session with a fresh one (browser profile persists on disk)."""
        log.info("recycling task session: %s", reason)
        old, self._client = self._client, None
        try:
            if old:
                await old.disconnect()
        finally:
            await self._connect()

    async def stop(self) -> None:
        async def _stop_inner() -> None:
            if self._client:
                await self._client.disconnect()
                self._client = None
        try:
            await asyncio.wait_for(
                asyncio.wrap_future(asyncio.run_coroutine_threadsafe(_stop_inner(), self._loop)), 10
            )
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)

    # -- public API used by the voice tools ---------------------------------

    def submit(self, description: str) -> Task:
        task = Task(id=next(self._ids), description=description)
        self._tasks[task.id] = task
        asyncio.run_coroutine_threadsafe(self._run(task), self._loop)
        return task

    def get(self, task_id: int | None = None) -> Task | None:
        if task_id is not None:
            return self._tasks.get(task_id)
        return self._tasks[max(self._tasks)] if self._tasks else None

    def running(self) -> list[Task]:
        return [t for t in self._tasks.values() if t.status in ("queued", "running")]

    # -- internals -----------------------------------------------------------

    async def _run(self, task: Task) -> None:
        assert self._client is not None and self._lock is not None
        async with self._lock:
            task.status = "running"
            task.started_at = time.monotonic()
            ctx_per_turn = 0
            log.info("task %d started: %s", task.id, task.description)
            try:
                await self._client.query(f"Task #{task.id}: {task.description}")
                async for msg in self._client.receive_response():
                    if isinstance(msg, AssistantMessage):
                        for block in msg.content:
                            if isinstance(block, ToolUseBlock):
                                task.steps.append(f"{block.name} {_short(block.input)}")
                            elif isinstance(block, TextBlock) and block.text.strip():
                                task.result = block.text.strip()   # keep the last text = final answer
                    elif isinstance(msg, ResultMessage):
                        if msg.is_error:
                            task.status = "failed"
                            task.result = task.result or f"The task failed: {msg.errors or msg.subtype}"
                        usage = msg.usage or {}
                        ctx_per_turn = sum(
                            usage.get(k, 0) or 0
                            for k in ("cache_read_input_tokens", "cache_creation_input_tokens", "input_tokens")
                        ) // max(msg.num_turns, 1)
                        log.info("task %d finished: %d turns, $%.3f, ~%dk context/turn", task.id,
                                 msg.num_turns, msg.total_cost_usd or 0, ctx_per_turn // 1000)
                if task.status != "failed":
                    task.status = "done"
                self._recent.append(f"- #{task.id} {task.status}: {_short(task.description, 140)} -> {_short(task.result, 160)}")
                del self._recent[:-RECENT_TASKS_KEPT]
                if ctx_per_turn > RECYCLE_AT_TOKENS:
                    await self._recycle(f"~{ctx_per_turn // 1000}k tokens/turn > {RECYCLE_AT_TOKENS // 1000}k")
            except Exception as e:  # noqa: BLE001 - surface anything to the user
                log.exception("task %d crashed", task.id)
                task.status = "failed"
                task.result = f"The task crashed: {type(e).__name__}: {e}"
                if self._client is None or "closed" in str(e).lower():
                    await self._recycle("session error")
            finally:
                task.finished_at = time.monotonic()
                self._write_log(task)
        # Hand the result back to the voice loop on *its* thread.
        assert self._main_loop is not None
        asyncio.run_coroutine_threadsafe(self._on_done(task), self._main_loop)

    @staticmethod
    def _write_log(task: Task) -> None:
        try:
            (TASK_LOGS / f"{task.id:04d}.log").write_text(
                f"{task.description}\n\nstatus: {task.status} ({task.elapsed:.1f}s)\n\n"
                + "\n".join(task.steps) + f"\n\nresult:\n{task.result}\n",
                encoding="utf-8",
            )
        except OSError:
            pass


def _short(value: object, n: int = 120) -> str:
    s = str(value).replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"
