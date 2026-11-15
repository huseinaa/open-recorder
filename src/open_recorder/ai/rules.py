"""The user's own editing rules: plain text in their config folder (never in a project or the repo),
added to every AI request after the built-in guide, which they win over. Edited in Settings."""
from __future__ import annotations

from pathlib import Path

from ..config import CONFIG_DIR
from ..logs import log

RULES_FILE = CONFIG_DIR / "rules.md"
MAX_CHARS = 8000   # the rules ride along with every request; past this they crowd out the timeline


def load_rules(path: Path | None = None) -> str:
    path = path or RULES_FILE
    try:
        return path.read_text(encoding="utf-8")[:MAX_CHARS]
    except FileNotFoundError:
        return ""
    except OSError as e:
        log.warning(f"could not read the editing rules ({e})")
        return ""


def save_rules(text: str, path: Path | None = None) -> str:
    path = path or RULES_FILE
    text = (text or "").replace("\r\n", "\n").strip()[:MAX_CHARS]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + ("\n" if text else ""), encoding="utf-8")
    return text
