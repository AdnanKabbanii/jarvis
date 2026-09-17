"""Run one task through the task runner and time it.
    python scripts/task_probe.py "Find the newest video on the MrBeast YouTube channel ..." """
import asyncio, sys, time
sys.path.insert(0, "."); sys.stdout.reconfigure(encoding="utf-8")
from dotenv import load_dotenv; load_dotenv(".env")
import logging; logging.basicConfig(level=logging.INFO, format="%(message)s")
from jarvis.task_runner import TaskRunner

async def main():
    done = asyncio.Event(); box = []
    async def on_done(t): box.append(t); done.set()
    r = TaskRunner(on_done=on_done); await r.start()
    try:
        t0 = time.perf_counter(); r.submit(sys.argv[1]); await asyncio.wait_for(done.wait(), 300)
        t = box[0]; print(f"{t.status} in {time.perf_counter()-t0:.0f}s, {len(t.steps)} tool calls")
        for s in t.steps: print("  -", s[:150])
        print("result:", t.result)
    finally:
        await r.stop()
asyncio.run(main())
