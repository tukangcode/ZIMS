"""Experimental challenge plugin framework for Luna.

The core crawler never solves CAPTCHA challenges. Plugins may turn a detected
challenge into a structured handoff event so an operator or authorized session
workflow can resume the crawl later.
"""

from dataclasses import dataclass, asdict
import time


@dataclass
class ChallengeEvent:
    url: str
    status: int = 0
    hint: str = ""
    plugin: str = "disabled"
    action: str = "stop"
    created_at: float = 0.0

    def to_dict(self):
        data = asdict(self)
        if not data["created_at"]:
            data["created_at"] = time.time()
        return data


class ChallengePlugin:
    name = "disabled"

    def on_challenge(self, url, status=0, hint=""):
        return ChallengeEvent(
            url=url,
            status=int(status or 0),
            hint=hint or "",
            plugin=self.name,
            action="stop",
            created_at=time.time(),
        )


class SessionHandoffPlugin(ChallengePlugin):
    """Pause-oriented adapter for externally obtained, authorized sessions."""

    name = "session_handoff"

    def on_challenge(self, url, status=0, hint=""):
        return ChallengeEvent(
            url=url,
            status=int(status or 0),
            hint=hint or "",
            plugin=self.name,
            action="session_required",
            created_at=time.time(),
        )


def get_challenge_plugin(name):
    mode = str(name or "disabled").strip().lower()
    if mode == "session_handoff":
        return SessionHandoffPlugin()
    return ChallengePlugin()
