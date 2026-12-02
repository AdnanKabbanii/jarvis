# Jarvis

A voice assistant that speaks Lebanese Arabic and English (mixed in the same sentence, the way people actually talk) and can do things on your computer while you keep talking to it.

You talk, it answers out loud in about a second. If you ask for something that needs a browser, files or a shell, it hands the job to a background Claude agent, keeps chatting, and tells you the result when it's done.

```
mic ──► ElevenLabs Scribe (STT) ──► Claude (voice) ──► ElevenLabs TTS ──► speaker
                                         │
                              run_task() │ async
                                         ▼
                          Claude Agent SDK (task runner)
                    Playwright browser (MCP) · files · shell · web
                                         │
                            result ──► spoken back to you
```

Built on [LiveKit Agents](https://github.com/livekit/agents), the [Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-python) and ElevenLabs. Developed and tested on Windows.

## Layout

| Path | What it is |
|---|---|
| `main.py` | The voice loop: turn detection, barge-in, preemptive generation, the tools the voice model can call |
| `jarvis/task_runner.py` | One long-lived Claude Agent SDK session with its own Chromium profile |
| `jarvis/prompts.py` | The persona and the task-runner rules |
| `jarvis/memory.py` | Markdown-file memory: profile, notes, transcripts, recall |
| `scripts/` | Voice lookup, memory import/consolidation, latency probes, a text-mode smoke test |

## Setup

You need Python 3.11+, Node.js (for Playwright MCP), the [LiveKit CLI](https://docs.livekit.io/home/cli/) and API keys for Anthropic and ElevenLabs.

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
.venv/Scripts/python main.py download-files
npx -y playwright install chromium
```

Copy `.env.example` to `.env` and fill in `ANTHROPIC_API_KEY`, `ELEVEN_API_KEY` and `JARVIS_USER_NAME`.

Then pick a voice. Either add a library voice in ElevenLabs, or make a Professional Voice Clone of yourself (Creator plan or higher; 30-60 minutes of natural Lebanese speech, one mic, one style works far better than reading their scripts). Find its ID with:

```bash
.venv/Scripts/python scripts/list_voices.py leban
```

and put it in `ELEVEN_VOICE_ID`. Without a voice ID, Jarvis runs in text mode.

## Run

Locally on your mic and speakers. No LiveKit account needed for this.

```powershell
.\jarvis.ps1                # audio, default mic
.\jarvis.ps1 -Mic C920      # pick a mic by name substring
.\jarvis.ps1 -Text          # text only
.\jarvis.ps1 -ListDevices
```

Or activate the venv and run `lk agent console main.py`. `lk` looks for `python3`, so on Windows copy `.venv/Scripts/python.exe` to `python3.exe` next to it.

For a web or phone client, create a LiveKit Cloud project (the free Build plan is enough), run `lk cloud auth`, add `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` to `.env`, start `lk agent dev`, and connect with the Agents Playground or the `agent-starter-react` template.

## Two listening modes

`JARVIS_EARS` decides who hears you:

| | `scribe` (default) | `openai` |
|---|---|---|
| Pipeline | Scribe v2 Realtime → Claude → ElevenLabs | gpt-realtime hears the audio, replies as text → ElevenLabs |
| Turn detection | Local VAD + Scribe server VAD | Semantic VAD inside the model (`JARVIS_EAGERNESS`) |
| Time to first word | ~1.2-1.5 s | ~0.7-0.9 s |
| Keys | Anthropic, ElevenLabs | Plus `OPENAI_API_KEY` |

In both modes the voice is ElevenLabs and the tasks go to Claude.

## What a task looks like

1. You: "افتح الـ Amazon وشوف كم سعر الـ AirPods Pro"
2. The voice model calls `run_task("Open amazon.com, search for AirPods Pro, report the price of the official Apple listing")` and says "ماشي، عم شوف".
3. The task runner drives Chromium through Playwright MCP and returns a one to three sentence result.
4. Jarvis cuts in with the answer, in whichever language you were speaking.

Anything that sends, posts, pays or deletes needs a spoken yes first; both prompts enforce this. Jarvis never types passwords or card numbers and never solves CAPTCHAs. It stops and asks you to do that step. The first time a site needs a login, sign in yourself in the Jarvis browser window; `browser-profile/` keeps the session.

Task logs go to `tasks/NNNN.log`.

## Memory

Everything lives in `memory/` as plain markdown you can edit:

- `profile.md` holds curated facts about you. To seed it from ChatGPT or Claude, run `scripts/import_memory.py --prompt`, paste the prompt into each assistant, save the answers to `memory/imports/chatgpt.md` and `memory/imports/claude.md`, then run `scripts/import_memory.py` to merge them.
- `notes.md` is where the `remember` tool appends things you tell it.
- `transcripts/` gets one file per session. The `recall` tool searches these and your notes.

`jarvis.ps1` runs `scripts/consolidate_memory.py` on every start. Once `notes.md` reaches 25 lines, Claude folds them into `profile.md` and moves the raw notes to `memory/archive/`.

Profile and notes are loaded into the prompts at startup, so restart after editing them. They are sent to the model providers on every turn. Don't put secrets in them.

## Tuning latency

| Setting | Where | Effect |
|---|---|---|
| `JARVIS_CHAT_MODEL`, `JARVIS_TASK_MODEL` | `.env` | Sonnet by default. Opus is smarter and about 1 s slower per turn |
| `JARVIS_TTS_MODEL` | `.env` | `eleven_flash_v2_5` (~75 ms, what voice clones are tuned on) or `eleven_v3_conversational` (~280 ms, more expressive) |
| `endpointing` `min_delay` / `max_delay` | `main.py` | How long Jarvis waits after you stop talking |
| `preemptive_generation` | `main.py` | Start generating before the turn is confirmed |

The target is 0.8-1.0 s from when you stop talking to the first word back.

## Cost

Rough numbers from late 2026; check current pricing.

An hour with the session open (about 40 exchanges, Jarvis talking for 15 minutes) comes to around $1.40 on Sonnet or $1.75 on Opus: $0.39 for Scribe, about $0.75 for TTS, the rest for the voice model. Each browser or file task adds $0.30-1.50, capped by `JARVIS_TASK_BUDGET_USD` (default 2).

Most ElevenLabs credits go to STT, because Scribe streams the whole time the session is open. The Creator plan covers about 4.5 hours a month. A wake word or idle timeout would cut that a lot (see below).

LiveKit costs nothing in console mode. A Claude Pro/Max subscription does not cover API or Agent SDK usage; you need a pay-as-you-go Anthropic Console key.

## Ideas / not done yet

- Wake word ("Jarvis") with openWakeWord or Porcupine, so the mic only streams when addressed
- Close the session after a few minutes of silence
- Try Speechmatics for STT; it claims Levantine and Arabic/English code-switching support
- More tools for the task runner: Gmail, calendar, home automation as MCP servers

## Contributing

Issues and pull requests are welcome. `.env`, `memory/`, `tasks/` and `browser-profile/` are git-ignored because they hold your keys, your personal memory and your logged-in browser sessions. Keep it that way.

## License

[MIT](LICENSE) © Adnan Kabbani
