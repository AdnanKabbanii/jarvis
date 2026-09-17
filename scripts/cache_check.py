"""Verify prompt caching + history on both providers with the real Jarvis prompt.
    python scripts/cache_check.py"""
import asyncio, json, os, sys, time
sys.path.insert(0, "."); sys.stdout.reconfigure(encoding="utf-8")
from dotenv import load_dotenv; load_dotenv(".env")
import aiohttp, anthropic
from jarvis.prompts import voice_instructions

INSTR = voice_instructions()

async def openai_realtime():
    model = os.getenv("JARVIS_REALTIME_MODEL", "gpt-realtime-2.1-mini")
    url = f"wss://api.openai.com/v1/realtime?model={model}"
    async with aiohttp.ClientSession() as s, s.ws_connect(url, headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"}) as ws:
        await ws.send_str(json.dumps({"type": "session.update", "session": {"type": "realtime", "instructions": INSTR, "output_modalities": ["text"]}}))
        async def turn(text):
            await ws.send_str(json.dumps({"type": "conversation.item.create", "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}))
            await ws.send_str(json.dumps({"type": "response.create"}))
            async for msg in ws:
                d = json.loads(msg.data)
                if d["type"] == "response.done":
                    r = d["response"]; u = r["usage"]
                    txt = "".join(c.get("text", "") for it in r["output"] for c in it.get("content", []))
                    print(f"  [{model}] in={u['input_tokens']} cached={u['input_token_details'].get('cached_tokens')} out={u['output_tokens']} | {txt[:70]}")
                    return
                if d["type"] == "error": print("  error:", d); return
        print("OpenAI realtime:")
        await turn("كيفك؟ أنا اسمي أدنان وبكرا عندي meeting مع Karim الساعة 3.")
        await turn("مع مين عندي meeting بكرا؟ وأي ساعة؟")   # history check
        await turn("شكرا")

def claude_voice():
    c = anthropic.Anthropic(); msgs = []
    print("Claude (scribe-mode voice LLM):")
    for text in ["كيفك؟ بكرا عندي meeting مع Karim الساعة 3.", "مع مين عندي meeting بكرا؟"]:
        msgs.append({"role": "user", "content": text})
        r = c.messages.create(model="claude-sonnet-5", max_tokens=300,
            system=[{"type": "text", "text": INSTR, "cache_control": {"type": "ephemeral"}}], messages=msgs)
        reply = "".join(b.text for b in r.content if b.type == "text"); msgs.append({"role": "assistant", "content": reply})
        u = r.usage
        print(f"  in={u.input_tokens} cache_write={u.cache_creation_input_tokens} cache_read={u.cache_read_input_tokens} | {reply[:70]}")

asyncio.run(openai_realtime()); claude_voice()
