import asyncio, os, sys, time
sys.path.insert(0, "."); sys.stdout.reconfigure(encoding="utf-8")
from dotenv import load_dotenv; load_dotenv(".env")
import logging; logging.basicConfig(level=logging.WARNING)
from livekit.plugins import elevenlabs

TEXT = "هلا هلا، وصلت الصوت منيح. شو بدك أعمل اليوم؟ Let me know."

async def probe(model, encoding):
    kw = {"encoding": encoding} if encoding else {}
    tts = elevenlabs.TTS(model=model, voice_id=os.environ["ELEVEN_VOICE_ID"], language="ar", **kw)
    t0 = time.perf_counter(); frames = 0; first = None; err = ""
    try:
        stream = tts.stream()
        for w in TEXT.split(" "):
            stream.push_text(w + " ")
        stream.end_input()
        async for ev in stream:
            frames += 1
            if first is None: first = time.perf_counter() - t0
        await stream.aclose()
    except Exception as e:
        err = f"{type(e).__name__}: {str(e)[:80]}"
    await tts.aclose()
    print(f"{model:24} {str(encoding):12} frames={frames:4} ttfb={first and round(first,2)} {err}")

async def main():
  from livekit.agents.utils import http_context
  async with http_context.open():
    for model in ["eleven_v3_conversational", "eleven_flash_v2_5"]:
        for enc in [None, "pcm_22050"]:
            await probe(model, enc)
asyncio.run(main())
