"""Stream an audio file through Scribe v2 Realtime the way the agent does and
time the final transcript.   python scripts/stt_probe.py tasks/fadi_test.mp3"""
import asyncio, sys, time
sys.path.insert(0, "."); sys.stdout.reconfigure(encoding="utf-8")
from dotenv import load_dotenv; load_dotenv(".env")
import logging; logging.basicConfig(level=logging.WARNING)
import av, numpy as np
from livekit import rtc
from livekit.agents import stt as lk_stt
from livekit.agents.utils import http_context
from livekit.plugins import elevenlabs

PAD = 4

def load_pcm16k(path):
    c = av.open(path); res = av.AudioResampler(format="s16", layout="mono", rate=16000); out = []
    for fr in c.decode(audio=0):
        for r in res.resample(fr): out.append(r.to_ndarray().tobytes())
    return b"".join(out)

async def run(server_vad, lang_detect=True):
    pcm = load_pcm16k(sys.argv[1] if len(sys.argv) > 1 else "tasks/fadi_test.mp3")
    pcm += bytes(16000 * 2 * PAD)   # PAD seconds of silence after the speech
    stt = elevenlabs.STT(model="scribe_v2_realtime", include_language_detection=lang_detect, server_vad=server_vad)
    async with http_context.open():
        stream = stt.stream()
        speech_bytes = len(pcm) - 16000 * 2 * PAD
        async def feed():
            step = 320 * 2  # 20ms
            flushed = False
            t_start = time.perf_counter()
            for n, i in enumerate(range(0, len(pcm), step)):
                chunk = pcm[i:i+step]
                stream.push_frame(rtc.AudioFrame(data=chunk, sample_rate=16000, num_channels=1, samples_per_channel=len(chunk)//2))
                if server_vad is None and not flushed and i + step >= speech_bytes + 16000 * 2 * 0.45:
                    stream.flush()   # what the pipeline does ~0.45s after local VAD end-of-speech
                    flushed = True
                # drift-free real-time pacing (Windows sleep granularity is ~15ms)
                await asyncio.sleep(max(0, t_start + (n + 1) * 0.02 - time.perf_counter()))
            return time.perf_counter()
        t0 = time.perf_counter(); feeder = asyncio.create_task(feed()); final = None
        async for ev in stream:
            if ev.type == lk_stt.SpeechEventType.FINAL_TRANSCRIPT:
                final = (time.perf_counter() - t0, ev.alternatives[0].text); break
        speech_end = speech_bytes / 32000
        print(f"lang_detect={lang_detect!s:5} server_vad={str(server_vad)[:40]:40}  speech ends at {speech_end:.1f}s -> final at {final[0]:.1f}s  (+{final[0]-speech_end:.1f}s)  \"{final[1]}\"" if final else "no final transcript")
        feeder.cancel(); await stream.aclose()
    await stt.aclose()

async def main():
    sv = {"vad_silence_threshold_secs": 0.5, "min_silence_duration_ms": 500, "min_speech_duration_ms": 150}
    await run(sv, lang_detect=True)      # what main.py uses
    await run(None, lang_detect=True)    # manual commit via flush(), for comparison
asyncio.run(main())
