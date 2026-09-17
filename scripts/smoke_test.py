"""Text-mode smoke test: Claude voice brain + background task runner, no audio.

    .venv/Scripts/python scripts/smoke_test.py
"""

import asyncio
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")  # Arabic on a Windows console

from dotenv import load_dotenv

load_dotenv()

from livekit.agents import AgentSession  # noqa: E402
from livekit.plugins import anthropic  # noqa: E402

from jarvis.task_runner import Task, TaskRunner  # noqa: E402
from main import Jarvis  # noqa: E402

logging.basicConfig(level=logging.WARNING)


async def main() -> None:
    done = asyncio.Event()
    finished: list[Task] = []

    async def on_done(task: Task) -> None:
        finished.append(task)
        done.set()

    runner = TaskRunner(on_done=on_done)
    await runner.start()
    try:
        async with AgentSession(llm=anthropic.LLM(model="claude-sonnet-5", max_tokens=600, caching="ephemeral")) as session:
            await session.start(Jarvis(runner))

            for text in [
                "كيفك يا جارفيس؟ شو عم تعمل؟",
                "What time is it?",
                "افتح example.com وقلي شو مكتوب بالعنوان",
            ]:
                t0 = time.perf_counter()
                result = await session.run(user_input=text)
                dt = time.perf_counter() - t0
                print(f"\n>>> {text}")
                for ev in result.events:
                    kind = type(ev).__name__
                    if kind == "ChatMessageEvent":
                        print(f"    jarvis ({dt:.1f}s): {ev.item.text_content}")
                    elif kind == "FunctionCallEvent":
                        print(f"    tool call: {ev.item.name}({ev.item.arguments})")
                    elif kind == "FunctionCallOutputEvent":
                        print(f"    tool out : {str(ev.item.output)[:160]}")

            print("\n... waiting for the background task ...")
            await asyncio.wait_for(done.wait(), timeout=240)
            t = finished[0]
            print(f"task #{t.id} {t.status} in {t.elapsed:.0f}s, {len(t.steps)} tool calls")
            for s in t.steps:
                print("   -", s)
            print("result:", t.result)
    finally:
        await runner.stop()


if __name__ == "__main__":
    asyncio.run(main())
