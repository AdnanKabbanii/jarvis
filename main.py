r"""Jarvis — Lebanese/English voice assistant.

Voice loop:  mic -> ElevenLabs Scribe v2 Realtime -> Claude -> ElevenLabs TTS -> speaker
Hands:       run_task() -> Claude Agent SDK (Playwright browser, files, shell) in the background

Run locally with your mic/speakers:   .\jarvis.ps1          (wraps `lk agent console`)
Run as a LiveKit agent (web/phone):   lk agent dev
"""

from __future__ import annotations

import logging
import os
import ssl
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()

import aiohttp  # noqa: E402
import certifi  # noqa: E402
from livekit import agents  # noqa: E402
from livekit.agents import (  # noqa: E402
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    RunContext,
    TurnHandlingOptions,
    function_tool,
    inference,
)
from livekit.plugins import anthropic, elevenlabs, openai, silero  # noqa: E402
from openai.types.realtime.audio_transcription import AudioTranscription  # noqa: E402
from openai.types.realtime.realtime_audio_input_turn_detection import SemanticVad  # noqa: E402

from jarvis import memory, sounds  # noqa: E402
from jarvis.prompts import voice_instructions  # noqa: E402
from jarvis.task_runner import Task, TaskRunner  # noqa: E402

log = logging.getLogger("jarvis")  # LiveKit configures the root logger
log.setLevel(os.getenv("JARVIS_LOG_LEVEL", "INFO"))
# `lk agent console` forces DEBUG; the ElevenLabs plugin then logs raw audio bytes.
logging.getLogger("livekit.plugins.elevenlabs").setLevel(os.getenv("JARVIS_LOG_LEVEL", "INFO"))


def voice_enabled() -> bool:
    return bool(os.getenv("ELEVEN_API_KEY")) and bool(os.getenv("ELEVEN_VOICE_ID"))


def ears_mode() -> str:
    """'openai'  -> gpt-realtime listens to the raw audio and thinks (text out), ElevenLabs speaks.
    'scribe'  -> Scribe STT -> Claude -> ElevenLabs (classic cascade)."""
    mode = os.getenv("JARVIS_EARS", "scribe").lower()
    if mode == "openai" and not os.getenv("OPENAI_API_KEY"):
        log.warning("JARVIS_EARS=openai but OPENAI_API_KEY is not set; using scribe")
        return "scribe"
    return mode


class Jarvis(Agent):
    def __init__(self, runner: TaskRunner) -> None:
        super().__init__(instructions=voice_instructions())
        self.runner = runner

    async def on_enter(self) -> None:
        # No spoken intro — just a short chime so you know it's listening.
        # Goes through say() so it plays inside the normal speech pipeline.
        if self.session.tts is not None:
            self.session.say("(online)", audio=sounds.frames(sounds.online_chime()), add_to_chat_ctx=False)

    # ---- tools the voice model can call ------------------------------------

    @function_tool()
    async def run_task(self, ctx: RunContext, description: str) -> str:
        """Delegate a job to the background agent. It has its own browser (it can read
        pages), files, shell and web search, and it finishes the whole job by itself.
        Describe the outcome the user wants; the agent chooses the steps. Do not ask it
        to merely open something. Returns immediately; the result is announced later.

        Args:
            description: The whole job in English: what to find, do, or change, and what
                to report back. Include URLs, names, exact text to type or send, and whether
                the user already confirmed any irreversible step (sending, posting, paying,
                deleting). If the user's request is unclear or incomplete, ask them first
                instead of calling this.
        """
        task = self.runner.submit(description)
        log.info("submitted task %d", task.id)
        return f"Task #{task.id} started in the background. Acknowledge briefly and wait."

    @function_tool()
    async def task_status(self, ctx: RunContext) -> str:
        """Check what the background agent is doing right now."""
        running = self.runner.running()
        if not running:
            last = self.runner.get()
            if last is None:
                return "No tasks have been run yet."
            return f"Nothing running. Last task #{last.id} is {last.status}: {last.result[:300]}"
        t = running[0]
        step = t.steps[-1] if t.steps else "starting"
        return f"Task #{t.id} running for {t.elapsed:.0f}s. Current step: {step}"

    @function_tool()
    async def remember(self, ctx: RunContext, fact: str) -> str:
        """Save one fact about the user for future conversations (a person, preference,
        plan, or correction). Keep it to one short sentence in English.

        Args:
            fact: The fact to remember, e.g. "Prefers meetings after 11am" or
                "Sister's name is Lina, lives in Paris".
        """
        memory.remember(fact)
        return "Saved."

    @function_tool()
    async def recall(self, ctx: RunContext, query: str) -> str:
        """Search past conversations and saved notes when the user asks what they told you
        before, or when you need a detail that isn't in what you already know.

        Args:
            query: A few keywords (names, places, topics) in the language they were said in.
        """
        return memory.recall(query)

    @function_tool()
    async def current_time(self, ctx: RunContext) -> str:
        """Current local date and time."""
        return datetime.now().strftime("%A %d %B %Y, %H:%M")


def prewarm(proc: JobProcess) -> None:
    """Runs once per worker process, before any session: everything slow or
    blocking lives here so the audio loop never stalls on it."""
    import unittest.mock  # noqa: F401  (pulled in lazily by a dependency)

    from livekit.agents.tokenize import basic

    basic.hyphenate_word("warmup")   # builds the hyphenation table used by transcript sync
    proc.userdata["vad"] = silero.VAD.load(
        # A bit more sensitive than the default 0.5 so quiet/soft speech still
        # opens a turn; Scribe hears more than Silero does otherwise.
        activation_threshold=0.35,
        min_silence_duration=0.45,
    )
    # Loading the CA bundle costs ~0.2-0.5s per SSL context; build them here, not in the session.
    proc.userdata["ssl"] = ssl.create_default_context(cafile=certifi.where())
    proc.userdata["llm"] = anthropic.LLM(
        model=os.getenv("JARVIS_CHAT_MODEL", "claude-sonnet-5"),
        max_tokens=300,          # spoken replies are short; caps worst-case latency
        caching="ephemeral",     # cache the system prompt + tool schemas
    )


server = AgentServer(
    setup_fnc=prewarm,
    num_idle_processes=1,   # keep one prewarmed process so a session starts instantly
    log_level=os.getenv("JARVIS_LOG_LEVEL", "INFO"),
)


@server.rtc_session(agent_name="jarvis")
async def entrypoint(ctx: JobContext) -> None:
    session: AgentSession | None = None

    async def announce(task: Task) -> None:
        # Called from the runner when a background task finishes.
        if session is None:
            return
        outcome = "finished" if task.status == "done" else "failed"
        await session.generate_reply(
            instructions=(
                f"Background task #{task.id} {outcome} ({task.elapsed:.0f}s). "
                f"It was: {task.description}\nResult: {task.result}\n"
                "Tell the user the outcome in one or two spoken sentences, in the same "
                "language they were using. Don't read URLs or lists."
            ),
            allow_interruptions=True,
        )

    runner = TaskRunner(on_done=announce)
    await runner.start()
    ctx.add_shutdown_callback(runner.stop)

    llm = ctx.proc.userdata["llm"]

    if voice_enabled() and ears_mode() == "openai":
        # Half-cascade: the realtime model hears the audio itself (no STT stage,
        # turn detection inside the model), replies as text, and ElevenLabs speaks
        # it in your voice. Claude keeps the hands (run_task).
        http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx.proc.userdata["ssl"]))
        ctx.add_shutdown_callback(http.close)
        session = AgentSession(
            llm=openai.realtime.RealtimeModel(
                model=os.getenv("JARVIS_REALTIME_MODEL", "gpt-realtime-2.1"),
                modalities=["text"],
                turn_detection=SemanticVad(
                    type="semantic_vad",
                    eagerness=os.getenv("JARVIS_EAGERNESS", "medium"),  # low | medium | high | auto
                    create_response=True,
                    interrupt_response=True,
                ),
                # Transcript of what you said: shown in the console and replayed into the
                # session on the 20-minute reconnect. Language is auto-detected (the realtime
                # endpoint rejects `language`/`languages` hints for this model, and a rejected
                # field voids the whole session.update, including modalities=["text"]).
                input_audio_transcription=AudioTranscription(model="gpt-4o-transcribe"),
                input_audio_noise_reduction="near_field",
                http_session=http,   # reuse the prebuilt SSL context; avoids a ~250ms stall on connect
            ),
            tts=elevenlabs.TTS(
                model=os.getenv("JARVIS_TTS_MODEL", "eleven_flash_v2_5"),
                voice_id=os.environ["ELEVEN_VOICE_ID"],
                **({"language": os.environ["JARVIS_TTS_LANGUAGE"]} if os.getenv("JARVIS_TTS_LANGUAGE") else {}),
                encoding="pcm_24000",
                http_session=http,
            ),
            # Start speaking the first sentence while the rest is still generating.
            turn_handling=TurnHandlingOptions(preemptive_generation={"enabled": True, "preemptive_tts": True}),
        )
    elif voice_enabled():
        # One shared HTTP session for ElevenLabs, on the prebuilt SSL context.
        http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx.proc.userdata["ssl"]))
        ctx.add_shutdown_callback(http.close)
        session = AgentSession(
            stt=elevenlabs.STT(
                model="scribe_v2_realtime",
                include_language_detection=True,   # Lebanese + English, switched mid-sentence
                # Let Scribe commit the transcript itself on silence. In the default
                # "manual" mode the final transcript waited on a flush from the local
                # VAD and arrived ~15s late.
                server_vad={
                    "vad_silence_threshold_secs": 0.5,
                    "min_silence_duration_ms": 500,
                    "min_speech_duration_ms": 150,
                },
                http_session=http,
            ),
            llm=llm,
            tts=elevenlabs.TTS(
                model=os.getenv("JARVIS_TTS_MODEL", "eleven_flash_v2_5"),   # PVCs are fine-tuned on Flash v2.5
                voice_id=os.environ["ELEVEN_VOICE_ID"],   # see scripts/list_voices.py
                **({"language": os.environ["JARVIS_TTS_LANGUAGE"]} if os.getenv("JARVIS_TTS_LANGUAGE") else {}),
                # v3 models stream MP3 frames the decoder rejects over the websocket;
                # PCM sidesteps the decoder entirely.
                encoding="pcm_24000",
                http_session=http,
            ),
            vad=ctx.proc.userdata["vad"],
            turn_handling=TurnHandlingOptions(
                # Semantic end-of-turn model. Runs locally (v1-mini) until LiveKit
                # keys are set; falls back to VAD for languages it doesn't cover.
                turn_detection=inference.TurnDetector(local_fallback=True),
                endpointing={"min_delay": 0.4, "max_delay": 3.0},
                # Start the LLM while the turn detector is still deciding; ~200-300ms saved.
                preemptive_generation={"enabled": True},
            ),
        )
    else:
        log.warning("ELEVEN_API_KEY / ELEVEN_VOICE_ID not set — running in TEXT mode "
                    "(in console, type your messages; press Ctrl+B if it asks for audio)")
        session = AgentSession(llm=llm)

    async def save_transcript() -> None:
        turns = [
            (item.role, item.text_content or "")
            for item in session.history.items
            if getattr(item, "type", "") == "message" and item.role in ("user", "assistant")
        ]
        path = memory.save_transcript(turns)
        if path:
            log.info("transcript saved: %s", path.name)

    ctx.add_shutdown_callback(save_transcript)
    await session.start(room=ctx.room, agent=Jarvis(runner))


if __name__ == "__main__":
    agents.cli.run_app(server)
