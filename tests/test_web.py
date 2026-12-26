"""Phase 5: the web interface's login, routes, headers, themes and static files."""

from __future__ import annotations

import asyncio
import os
import re
import time

import httpx2
import pytest

from one_ring import api, auth, cli, web, web_auth
from one_ring.themes import TOKENS

PORT = 47999
BASE = f"http://127.0.0.1:{PORT}"


@pytest.fixture
def app(ring):
    auth.ensure()
    ring.summary()  # creates an empty index
    return api.build(PORT)


def send(app, method, path, headers=None, **kwargs):
    async def run():
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url=BASE) as client:
            return await client.request(method, path, headers=headers or {}, **kwargs)
    return asyncio.run(run())


def login(app, code, headers=None):
    return send(app, "POST", web.LOGIN, {"origin": BASE} if headers is None else headers,
                json={"code": code})


def bearer(token):
    return {"authorization": f"Bearer {token}"}


@pytest.mark.parametrize("path", sorted(web.PUBLIC))
def test_static_needs_no_token_and_carries_the_policy(app, path):
    response = send(app, "GET", path)
    assert response.status_code == 200
    assert response.headers["content-security-policy"] == web.CSP
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "unsafe" not in web.CSP


def test_only_listed_files_are_served(app):
    for path in ("/static/app.py", "/static/../web.py", "/static/", "/index.html",
                 "/static/%2e%2e/api.py", "/static/vendor/framekit/VENDORED.md"):
        assert send(app, "GET", path).status_code == 401, path


def test_host_and_origin_are_checked_on_static_files_too(app):
    assert send(app, "GET", "/", {"host": "evil.example"}).status_code == 421
    assert send(app, "GET", "/", {"origin": "http://evil.example"}).status_code == 403
    assert send(app, "GET", "/", {"sec-fetch-site": "cross-site"}).status_code == 403


def test_a_code_gives_one_read_only_session(app):
    code = web_auth.create_code()
    assert code not in "".join(os.listdir(web_auth.codes_path()))  # only a hash is stored
    first = login(app, code)
    session = first.json()["session"]
    assert session != auth.read()
    assert login(app, code).status_code == 401
    assert send(app, "GET", "/api/v1/activity", bearer(session)).status_code == 200
    for method, path in (("POST", "/mcp"), ("GET", "/openapi.json")):
        assert send(app, method, path, bearer(session)).status_code == 403
    assert send(app, "DELETE", "/api/v1/repos", bearer(session)).status_code == 405
    assert send(app, "POST", web.LOGOUT, bearer(session)).status_code == 204
    assert send(app, "GET", "/api/v1/activity", bearer(session)).status_code == 401


def test_rotating_the_token_ends_sessions(app):
    session = login(app, web_auth.create_code()).json()["session"]
    auth.rotate()
    assert send(app, "GET", "/api/v1/overview", bearer(session)).status_code == 401


def test_expired_and_wrong_codes(app):
    code = web_auth.create_code()
    old = time.time() - web_auth.CODE_TTL - 5
    os.utime(next(web_auth.codes_path().iterdir()), (old, old))
    assert login(app, code).status_code == 401
    assert login(app, "x" * 43).status_code == 401
    assert login(app, 7).status_code == 400


def test_login_rejects_other_shapes(app):
    code = web_auth.create_code()
    assert login(app, code, headers={}).status_code == 403  # no Origin
    assert send(app, "POST", web.LOGIN, {"origin": BASE, "content-type": "text/plain"},
                content=code).status_code == 415
    assert login(app, "x" * 5000).status_code == 413
    assert send(app, "GET", web.LOGIN).status_code == 405
    assert login(app, code).status_code == 200  # none of the above used it up


def test_web_command_prints_a_working_link_without_the_token(app, capsys):
    assert cli.main(["web", "--port", str(PORT)]) == 0
    out = capsys.readouterr().out.strip()
    match = re.fullmatch(rf"{BASE}/#code=([A-Za-z0-9_-]+)", out)
    assert match and auth.read() not in out
    assert login(app, match[1]).status_code == 200


@pytest.mark.parametrize("name", TOKENS)
def test_theme_colours_meet_contrast(name):
    p = web.palette(name)
    for ground in (p["canvas"], p["surface"], p["surface-2"]):
        for colour in ("ink", "muted", "primary", "accent", "error", "success"):
            assert web.contrast(p[colour], ground) >= 4.5, (name, colour, ground)
        assert web.contrast(p["control"], ground) >= 3, (name, "control", ground)
    assert web.contrast(p["on-primary"], p["primary"]) >= 4.5
    assert f'data-theme="{name}"' in web.themes_css()


def test_page_makes_no_external_requests_and_uses_no_html_sinks():
    ours = [web.ROOT / n for n in ("index.html", "app.js", "boot.js", "app.css")]
    for path in ours:
        source = path.read_text()
        assert not re.search(r"(src|href|url\()=?[\"'(]*https?://", source), path
        assert not re.search(
            r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|DOMParser|"
            r"srcdoc|setAttribute\(.style|cssText|<style|\sstyle=", source), path
    for name in web.FILES.values():
        assert (web.ROOT / name).is_file(), name
    assert (web.ROOT / "vendor/framekit/LICENSE").is_file()
