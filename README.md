# Jarvis

Lebanese/English voice assistant that talks in real time and can actually do things
(its own browser, files, shell) in the background.

```
mic ──► ElevenLabs Scribe v2 Realtime ──► Claude (voice) ──► ElevenLabs TTS ──► speaker
                                              │
                                   run_task() │ async
                                              ▼
                              Claude Agent SDK (task runner)
                        Playwright browser (MCP) · files · shell · web
                                              │
                                 result ──► spoken back to you
```

- `main.py` — the voice loop (LiveKit Agents). Turn detection, barge-in, preemptive generation.
- `jarvis/task_runner.py` — one persistent Claude Agent SDK session with a logged-in Chromium profile.
- `jarvis/prompts.py` — the Lebanese persona and the task-runner rules (no credentials, confirm before irreversible actions).
- `scripts/list_voices.py` — find your `ELEVEN_VOICE_ID`.

## Setup

1. Keys → copy `.env.example` to `.env` and fill in `ANTHROPIC_API_KEY`, `ELEVEN_API_KEY`.
2. Voice → Professional Voice Clone in the ElevenLabs UI (Creator plan+). Record or upload 30–60+ min of yourself
   talking naturally in Lebanese (not reading their English/MSA scripts), one style, one mic. After fine-tuning:
   ```bash
   .venv/Scripts/python scripts/list_voices.py leban
   ```
   and put the ID in `ELEVEN_VOICE_ID`.
3. Install (Python 3.11+, Node.js for Playwright MCP):
   ```bash
   python -m venv .venv
   .venv/Scripts/pip install -r requirements.txt
   .venv/Scripts/python main.py download-files
   npx -y playwright install chromium
   ```

## Run

Local, on your mic and speakers (no LiveKit account needed). Uses the LiveKit CLI (`winget install LiveKit.LiveKitCLI`):

```powershell
.\jarvis.ps1                # audio, default mic
.\jarvis.ps1 -Text          # text only
.\jarvis.ps1 -Mic C920      # other mic (name substring)
.\jarvis.ps1 -ListDevices
```

Or directly: activate the venv, then `lk agent console main.py`.
(`python main.py console` still works but LiveKit has deprecated it. Note: `lk` looks for `python3`, so copy `.venv/Scripts/python.exe` to `python3.exe` next to it on Windows.)

Later, for a web/phone client: create a free LiveKit Cloud project, `lk cloud auth`, add `LIVEKIT_URL/API_KEY/API_SECRET` to `.env`,
run `lk agent dev`, and connect with the LiveKit Agents Playground or the `agent-starter-react` template.

## Two "ears" modes

`JARVIS_EARS` in `.env` picks who listens and thinks:

| | `scribe` (default) | `openai` |
|---|---|---|
| Pipeline | mic → Scribe v2 Realtime → Claude Sonnet 5 → ElevenLabs | mic → **gpt-realtime-2.1** (hears audio, text out) → ElevenLabs |
| Turn detection | local VAD + Scribe server VAD | semantic VAD inside the model (`JARVIS_EAGERNESS`) |
| Latency to first word | ~1.2–1.5 s | ~0.7–0.9 s |
| Needs | ElevenLabs + Anthropic keys | + `OPENAI_API_KEY` |

Either way the voice is yours (ElevenLabs) and the hands are Claude (`run_task`).

## How a task flows

1. You: "افتح الـ Amazon وشوف كم سعر الـ AirPods Pro"
2. Voice Claude calls `run_task("Open amazon.com, search for AirPods Pro, report the price of the official Apple listing")` and says "ماشي، عم شوف".
3. The task runner drives Chromium through Playwright MCP, then returns a 1–3 sentence result.
4. Jarvis interrupts with the answer in whatever language you were using.

Anything that sends / posts / pays / deletes requires a spoken "yes" first (enforced in both prompts). Passwords, cards and CAPTCHAs are never touched — Jarvis stops and tells you to do that step.
The first time a site needs login, do it yourself in the Jarvis browser (`browser-profile/` keeps you signed in).

Task logs land in `tasks/NNNN.log`.

## Memory (what Jarvis knows about you)

- `memory/profile.md` — curated facts. Build it from your ChatGPT / Claude memories:
  1. `.venv\Scripts\python scripts\import_memory.py --prompt` → paste that prompt into ChatGPT and into Claude.
  2. Save each answer as `memory/imports/chatgpt.md`, `memory/imports/claude.md` (Claude also has Settings → Memory → export).
  3. `.venv\Scripts\python scripts\import_memory.py` → Claude merges and dedupes them into `profile.md`. Edit it freely.
- `memory/notes.md` — Jarvis appends here via its `remember` tool when you tell it something worth keeping. Delete lines you don't want.
- Both files are injected into the voice and task prompts at startup (so restart after editing). Everything in them is sent to the model providers with each turn — keep secrets out.
- **Dreaming**: `jarvis.ps1` runs `scripts/consolidate_memory.py` before each start; once `notes.md` reaches 25 lines, Claude folds them into `profile.md` (updating/deduping) and archives the raw notes in `memory/archive/`. Same pattern ChatGPT ("Dreaming") and Claude use — always-on core memory, tidied in the background, no retrieval per turn.
- **Transcripts + recall**: each session is saved to `memory/transcripts/`; the `recall` tool searches notes and transcripts when you ask "what did I tell you about…".

## Tuning latency

| Knob | Where | Effect |
|---|---|---|
| `JARVIS_CHAT_MODEL` / `JARVIS_TASK_MODEL` | `.env` | `claude-sonnet-5` (default). Opus 5 is smarter but ~1 s slower per turn |
| `JARVIS_TTS_MODEL` | `.env` | `eleven_flash_v2_5` (default, ~75 ms, what your PVC is fine-tuned on) or `eleven_v3_conversational` (~280 ms, more expressive, for library voices) |
| `min_endpointing_delay` / `max_endpointing_delay` | `main.py` | How long Jarvis waits after you stop talking |
| `preemptive_generation=True` | `main.py` | Starts thinking before the turn is confirmed |

Target: ~0.8–1.0 s from you stopping to Jarvis's first word.

## Costs and plans (Sept 2026)

| Service | Plan | Price |
|---|---|---|
| Anthropic API | Console, pay-as-you-go (Claude Pro/Max subscription does **not** cover the API or the Agent SDK) | Opus 5 $5 / $25 per M tokens in/out · Sonnet 5 $2 / $10 · Haiku 4.5 $1 / $5 · cached input at 10% |
| OpenAI API (only for `JARVIS_EARS=openai`) | Platform account, pay-as-you-go | gpt-realtime-2.1: $32 / M audio input tokens ≈ $0.019 per minute of listening (silence is free); text output at token rates |
| ElevenLabs | **Creator $22/mo** (Professional Voice Cloning, 1 slot, 121k credits). Starter $6 if you use a library voice. Free tier: no commercial license, ~20 min of use. | STT Scribe v2 Realtime $0.39/hr · TTS Flash / v3 conversational $0.05 per 1k chars · overage pay-as-you-go |
| LiveKit | Nothing for console mode. Cloud **Build** plan free (1,000 agent min + 5,000 WebRTC min / month) when you add a web/phone client. Self-host is free. | $0 |
| Playwright / Chromium / turn detector / VAD | — | $0 |

**Per hour of open session** (~40 exchanges, Jarvis speaks ~15 min):
STT $0.39 + TTS ~$0.75 + voice LLM ~$0.60 (Opus 5) / ~$0.25 (Sonnet 5) ≈ **$1.75/hr Opus, $1.40/hr Sonnet**.
Each browser/file task on top: **$0.30–$1.50** (capped by `JARVIS_TASK_BUDGET_USD`, default 2).

**ElevenLabs credits:** ~27k credits per session-hour, 73% of it STT, because Scribe streams for as long as the session is open.
Creator ≈ 4.5 h/month before overage; Pro ($99) ≈ 22 h. A wake word / push-to-talk and an idle timeout cut that by most of it.

**Typical personal use** (30 min/day + a few tasks): ≈ $50–75/month on Opus 5, ≈ $40–50 on Sonnet 5.

## Next steps

- Wake word ("Jarvis") with openWakeWord or Picovoice Porcupine so the mic only streams when addressed.
- Idle timeout: close the session after N minutes of silence.
- Test Speechmatics as an STT alternative — it explicitly claims Levantine + Arabic/English code-switching.
- Web/phone client via LiveKit Cloud Build plan.
- More hands: Gmail, calendar, home automation as MCP servers in `task_runner.py`.

## Contributing

Issues and pull requests are welcome. Never commit your `.env`, `memory/`, `tasks/` or `browser-profile/` — they hold your keys, personal memory and logged-in sessions (all are git-ignored).

## License

[MIT](LICENSE) © Adnan Kabbani
