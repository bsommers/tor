"""The web interface: static files, theme CSS from ``themes.py``, and the login routes.

The page reads the same ``/api/v1`` as everything else. Static files hold no data and
need no token; only the exact paths listed here are served.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import Response

from . import auth, web_auth
from .themes import DEFAULT_THEME, TOKENS

ROOT = Path(__file__).parent / "webui"
PAGES = ("/", "/repos", "/repo", "/branches", "/worktrees", "/prs")
_TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
          ".html": "text/html"}
FILES = {f"/static/{name}": name for name in (
    "app.js", "boot.js", "app.css", "art/ring.svg", "art/peaks.svg", "art/knot.svg",
    "vendor/framekit/index.js", "vendor/framekit/styles.css")}
GENERATED = ("/static/themes.css", "/static/themes.json")
PUBLIC = frozenset((*PAGES, *FILES, *GENERATED))
LOGIN = "/web/login"
LOGOUT = "/web/logout"
MAX_LOGIN_BODY = 1024

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
       "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types 'none'")


def _rgb(colour: str) -> tuple[int, int, int]:
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def mix(a: str, b: str, share: float) -> str:
    """``share`` of colour ``a`` over colour ``b``."""
    return "#" + "".join(f"{round(x * share + y * (1 - share)):02x}"
                         for x, y in zip(_rgb(a), _rgb(b)))


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio."""
    def channel(c: int) -> float:
        x = c / 255
        return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4

    def luminance(colour: str) -> float:
        r, g, blue = (channel(c) for c in _rgb(colour))
        return 0.2126 * r + 0.7152 * g + 0.0722 * blue

    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def palette(name: str) -> dict:
    """The shared tokens of a theme plus the shades only the web needs."""
    t = TOKENS[name]
    ink, canvas = t["foreground"], t["background"]
    on_primary = max((canvas, "#ffffff", "#000000"), key=lambda c: contrast(c, t["primary"]))
    return {
        "label": t["label"], "dark": t["dark"], "frame": t["border"],
        "canvas": canvas, "surface": t["surface"],
        "surface-2": mix(ink, t["surface"], 0.035), "ink": ink,
        "muted": mix(ink, canvas, 0.75), "divider": mix(ink, canvas, 0.18),
        "control": mix(ink, canvas, 0.52), "primary": t["primary"],
        "on-primary": on_primary, "accent": t["accent"], "error": t["error"],
        "success": t["success"],
    }


def themes_css() -> str:
    def block(selector: str, name: str) -> str:
        p = palette(name)
        body = "".join(f"--or-{key}:{value};" for key, value in p.items()
                       if isinstance(value, str) and value.startswith("#"))
        return f"{selector}{{color-scheme:{'dark' if p['dark'] else 'light'};{body}}}\n"

    return (block(":root", "plain-light")
            + "@media (prefers-color-scheme: dark){" + block(":root", "plain-dark") + "}\n"
            + "".join(block(f':root[data-theme="{name}"]', name) for name in TOKENS))


def _themes_json() -> str:
    return json.dumps({"default": DEFAULT_THEME,
                       "themes": {name: palette(name) for name in TOKENS}})


def _body(path: str) -> tuple[bytes, str]:
    if path == "/static/themes.css":
        return themes_css().encode(), "text/css"
    if path == "/static/themes.json":
        return _themes_json().encode(), "application/json"
    name = FILES.get(path, "index.html")
    return (ROOT / name).read_bytes(), _TYPES[Path(name).suffix]


def register(app: FastAPI, sessions: web_auth.Sessions) -> None:
    def static(request: Request):
        body, media = _body(request.url.path)
        return Response(body, media_type=media)

    for path in sorted(PUBLIC):
        app.add_api_route(path, static, methods=["GET", "HEAD"], include_in_schema=False)

    async def login(request: Request):
        try:
            code = json.loads(await request.body())["code"]
            if not isinstance(code, str) or not 20 <= len(code) <= 200:
                raise ValueError
        except (ValueError, KeyError, TypeError, RecursionError):
            return Response(status_code=400)
        if not web_auth.redeem(code):
            return Response(status_code=401)
        token = sessions.issue(auth.read())
        return Response(json.dumps({"session": token}), media_type="application/json")

    def logout(request: Request):
        sessions.revoke(request.headers.get("authorization", "").partition(" ")[2].strip())
        return Response(status_code=204)

    app.add_api_route(LOGIN, login, methods=["POST"], include_in_schema=False)
    app.add_api_route(LOGOUT, logout, methods=["POST"], include_in_schema=False)
