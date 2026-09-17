"""Jarvis "dreaming": fold memory/notes.md into memory/profile.md when it has grown.
    python scripts/consolidate_memory.py          # only if notes >= threshold
    python scripts/consolidate_memory.py --force  # always
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from jarvis import memory  # noqa: E402

if "--force" in sys.argv or memory.needs_consolidation():
    print("dreaming:", memory.consolidate())
else:
    print("memory is tidy; nothing to consolidate")
