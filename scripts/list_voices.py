"""List the voices on your ElevenLabs account so you can pick ELEVEN_VOICE_ID.

    python scripts/list_voices.py            # all voices
    python scripts/list_voices.py leban      # filter by name/labels
"""

import json
import os
import sys
import urllib.request

from dotenv import load_dotenv

load_dotenv()

key = os.environ.get("ELEVEN_API_KEY")
if not key:
    sys.exit("ELEVEN_API_KEY missing (put it in .env)")

req = urllib.request.Request("https://api.elevenlabs.io/v2/voices?page_size=100", headers={"xi-api-key": key})
voices = json.load(urllib.request.urlopen(req))["voices"]
needle = (sys.argv[1] if len(sys.argv) > 1 else "").lower()

for v in voices:
    labels = " ".join(f"{k}={val}" for k, val in (v.get("labels") or {}).items())
    line = f"{v['voice_id']}  {v['name']:<24} {labels}"
    if needle in line.lower():
        print(line)

if not any(needle in (v["name"] + json.dumps(v.get("labels") or {})).lower() for v in voices):
    print("\nNo match. Add a Lebanese voice from the Voice Library (search 'Lebanese' or 'Fadi') "
          "to My Voices, or clone one, then run this again.")
