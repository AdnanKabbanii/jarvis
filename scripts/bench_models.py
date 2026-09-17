import asyncio, sys, time
sys.path.insert(0, "."); sys.stdout.reconfigure(encoding="utf-8")
from dotenv import load_dotenv; load_dotenv()
from livekit.agents import AgentSession
from livekit.plugins import anthropic
from jarvis.task_runner import TaskRunner
from main import Jarvis

async def main():
    runner = TaskRunner(on_done=lambda t: asyncio.sleep(0))
    for model in ["claude-sonnet-5"]:
        async with AgentSession(llm=anthropic.LLM(model=model, max_tokens=600, caching="ephemeral")) as session:
            await session.start(Jarvis(runner))
            times = []
            for text in ["كيفك يا جارفيس؟", "What time is it?", "شو رأيك نطلع عشا اليوم؟"]:
                t0 = time.perf_counter()
                r = await session.run(user_input=text)
                times.append(time.perf_counter() - t0)
                reply = [e.item.text_content for e in r.events if type(e).__name__ == "ChatMessageEvent"]
                print(f"  [{model}] {times[-1]:.1f}s  {text} -> {reply[-1] if reply else '?'}")
            print(f"{model}: avg {sum(times)/len(times):.1f}s\n")
asyncio.run(main())
