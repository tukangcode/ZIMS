"""Experimental challenge plugin framework for Luna.

The core crawler never solves CAPTCHA challenges by itself. Plugins may turn a
detected challenge into a structured handoff event so an operator or authorized
session workflow can resume the crawl later, or hand the challenge to an
external CAPTCHA-solving API (core/captcha_resolvers.py).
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
    token: str = ""
    created_at: float = 0.0

    def to_dict(self):
        data = asdict(self)
        if not data["created_at"]:
            data["created_at"] = time.time()
        return data


class ChallengePlugin:
    name = "disabled"

    def on_challenge(self, url, status=0, hint="", html=""):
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

    def on_challenge(self, url, status=0, hint="", html=""):
        return ChallengeEvent(
            url=url,
            status=int(status or 0),
            hint=hint or "",
            plugin=self.name,
            action="session_required",
            created_at=time.time(),
        )


class CaptchaSolverPlugin(ChallengePlugin):
    """Auto-solve Turnstile / reCAPTCHA challenges through a solving API.

    Uses the `captcha` config section (provider, api_key, timeout_sec,
    max_solves_per_job). Each solve costs money on the provider side, so the
    per-instance counter caps how many solves one crawl job may consume.
    """

    name = "captcha_solver"

    def __init__(self, cfg=None):
        self.cfg = dict(cfg or {})
        self.solves_used = 0

    def _captcha_cfg(self):
        if self.cfg:
            return self.cfg
        from core.config import load_config
        return dict(load_config().get("captcha") or {})

    def on_challenge(self, url, status=0, hint="", html=""):
        cfg = self._captcha_cfg()
        max_solves = int(cfg.get("max_solves_per_job") or 50)
        if not cfg.get("api_key"):
            return ChallengeEvent(
                url=url, status=int(status or 0),
                hint="captcha_solver selected but no API key configured",
                plugin=self.name, action="stop", created_at=time.time())
        if not cfg.get("auto_solve", True):
            return ChallengeEvent(
                url=url, status=int(status or 0),
                hint="captcha auto_solve is disabled in settings",
                plugin=self.name, action="stop", created_at=time.time())
        if self.solves_used >= max_solves:
            return ChallengeEvent(
                url=url, status=int(status or 0),
                hint=f"captcha solve budget reached ({max_solves})",
                plugin=self.name, action="stop", created_at=time.time())
        try:
            from core.captcha_resolvers import (detect_captcha_kind,
                                                extract_turnstile_sitekey,
                                                solve_turnstile)
            kind = detect_captcha_kind(html)
            sitekey = extract_turnstile_sitekey(html)
            token = solve_turnstile(sitekey, url, kind=kind,
                                    provider=cfg.get("provider"),
                                    api_key=cfg.get("api_key"),
                                    timeout=cfg.get("timeout_sec"),
                                    base_url=cfg.get("base_url", ""), log=None)
        except Exception as exc:  # solver outage must not kill the crawl silently
            return ChallengeEvent(
                url=url, status=int(status or 0),
                hint=f"solver failed: {str(exc)[:160]}",
                plugin=self.name, action="stop", created_at=time.time())
        self.solves_used += 1
        return ChallengeEvent(
            url=url, status=int(status or 0),
            hint=f"solved {kind} via {cfg.get('provider') or 'upgradein'} API",
            plugin=self.name, action="captcha_solved", token=token,
            created_at=time.time())


def get_challenge_plugin(name, cfg=None):
    mode = str(name or "disabled").strip().lower()
    if mode == "session_handoff":
        return SessionHandoffPlugin()
    if mode in ("captcha_solver", "captcha", "auto"):
        return CaptchaSolverPlugin(cfg)
    return ChallengePlugin()
