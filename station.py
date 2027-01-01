"""Operator authorization and streaming gateway for QSO One Headless."""
import asyncio as a
import ipaddress
import logging
import os
import re
import secrets
import sys
from pathlib import Path

from aiohttp import ClientError, WSMsgType, web

import access
import enrollment
import headless
from headless import Problem

HEADLESS = headless.configured()
ROOT = Path(__file__).parent / "web"
EXTERNAL = os.getenv("PUBLIC_ORIGIN", "")
ORIGINS = {"http://localhost:9443", "http://127.0.0.1:9443"}
if EXTERNAL:
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:[0-9]+)?", EXTERNAL):
        raise SystemExit(
            "PUBLIC_ORIGIN must be an HTTPS origin without a trailing slash"
        )
    ORIGINS.add(EXTERNAL)
HAMNET = os.getenv("HAMNET_ORIGIN", "")
if HAMNET:
    if (not re.fullmatch(r"http://[0-9.]+", HAMNET)
            or ipaddress.ip_address(HAMNET[7:]) not in ipaddress.ip_network("44.128.0.0/10")):
        raise SystemExit("HAMNET_ORIGIN must be an HTTP HAMNET IPv4 origin on port 80")
HAMNET_HOST = os.getenv("HAMNET_HOST", "").lower()
if HAMNET_HOST and (not HAMNET or not re.fullmatch(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.wg\.hamnet\.cloud", HAMNET_HOST
)):
    raise SystemExit("Expected a single assigned hostname under wg.hamnet.cloud")


def tunnel_origins():
    origins = {HAMNET} if HAMNET else set()
    if HAMNET and HAMNET_HOST:
        origins.add("http://" + HAMNET_HOST)
    return origins


CONFIG = os.getenv("STATION_CONFIG")
ACCESS = access.Registry(CONFIG, "/var/lib/relay/owned/access.db") if CONFIG else None
APPROVALS = Path("/run/relay/owned")
APPROVAL_SECONDS = 120
busy = a.Lock()
AUTO_LOGIN = os.getenv("RELAY_AUTO_LOGIN") == "1"
REQUIRE_OTP = os.getenv("RELAY_REQUIRE_OTP") == "1"
LOGIN_TOKEN = web.ResponseKey("login_token", tuple) if hasattr(web, "ResponseKey") else "login_token"
ONBOARDING = web.ResponseKey("onboarding", str) if hasattr(web, "ResponseKey") else "onboarding"


async def race(*jobs):
    tasks = [a.create_task(c) for c in jobs]
    try:
        done, _ = await a.wait(tasks, return_when=a.FIRST_COMPLETED)
        for t in done:
            t.result()
    finally:
        for t in tasks:
            t.cancel()
        await a.gather(*tasks, return_exceptions=True)



async def audio_status(req):
    if via_tunnel(req) or req.host not in ("localhost:9443", "127.0.0.1:9443"):
        raise web.HTTPForbidden()
    snapshot = HEADLESS.snapshot
    return web.json_response({"automatic": True, "online": HEADLESS.ready,
                              "phase": "connected" if HEADLESS.ready else "waiting",
                              "operator": HEADLESS.operator is not None,
                              "display": snapshot.get("frames", {}),
                              "levels": snapshot.get("levels", {})})


def check_origin(req):
    origin = req.headers.get("Origin", "")
    allowed = tunnel_origins() if via_tunnel(req) else ORIGINS
    if origin not in allowed or origin.split("://")[-1] != req.host:
        raise web.HTTPForbidden()


async def operator_voice(req):
    check_origin(req)
    return await HEADLESS.voice(req)


async def fresh_session(ws, *, remote=False):
    choice = ws.get(ONBOARDING)
    if choice not in ("include", "exclude"):
        raise Problem("Confirm your amateur radio licence before connecting.")
    options = dict(licensed=True, private=choice == "exclude")
    if ws.get(LOGIN_TOKEN):
        options["login"] = list(enrollment.credentials(ACCESS, *ws[LOGIN_TOKEN]))
    await HEADLESS.session(ws, options, race)


def via_tunnel(req):
    return req.headers.get("X-Relay-Port") == "8081"


def approve(code):
    if not re.fullmatch(r"[0-9]{10}", code):
        raise SystemExit("Expected the ten digits shown in the browser")
    try:
        (APPROVALS / ("pending-" + code)).rename(APPROVALS / ("approved-" + code))
    except FileNotFoundError:
        raise SystemExit("Unknown or expired request") from None


async def authorize(ws):
    # Approval belongs to this socket. No HTTP endpoint can grant it.
    if len(list(APPROVALS.glob("pending-*"))) >= 8:
        raise Problem("Too many pending requests. Try again later.")
    code = f"{secrets.randbelow(10**10):010d}"
    pending = APPROVALS / ("pending-" + code)
    approved = APPROVALS / ("approved-" + code)
    if approved.exists():
        raise Problem("Please reconnect for a new code.")
    pending.touch(exist_ok=False)
    try:
        await ws.send_json({"approval": code, "expires": APPROVAL_SECONDS})
        async with a.timeout(APPROVAL_SECONDS):
            while not approved.exists():
                await a.sleep(0.5)
    except TimeoutError:
        raise Problem("Approval expired. Request a new session.") from None
    finally:
        pending.unlink(missing_ok=True)
        approved.unlink(missing_ok=True)


async def remote_session(ws):
    # Read pongs and disconnects while waiting. A pending visitor cannot
    # reserve the station or send input before the local owner approves.
    waiting = a.create_task(authorize(ws))
    browser = a.create_task(ws.receive())
    try:
        await a.wait((waiting, browser), return_when=a.FIRST_COMPLETED)
    finally:
        waiting.cancel()
        browser.cancel()
        await a.gather(waiting, browser, return_exceptions=True)
    if not browser.cancelled():
        return
    waiting.result()
    if busy.locked():
        raise Problem("Station in use. Try again later.")
    async with busy:
        await fresh_session(ws, remote=True)


async def browser_access(req):
    if not via_tunnel(req) or ACCESS is None:
        if req.method == "GET":
            return web.json_response({"enabled": False})
        raise web.HTTPForbidden()
    token = req.cookies.get(access.COOKIE, "")
    if req.method == "GET":
        state = ACCESS.state(token)
        state["requireOtp"] = REQUIRE_OTP
        if AUTO_LOGIN and ACCESS.remember and state["status"] == "approved":
            state["autoLogin"] = True
            state["hasLogin"] = enrollment.status(ACCESS, token)
            if ACCESS.voip_number:
                state["telephone"] = enrollment.telephone(ACCESS, token)
            state["browserRef"] = access.digest(token)[:16]
            if not state["hasLogin"]:
                state["enrollmentEmail"] = ACCESS.enrollment_email
            with ACCESS.transaction() as db:
                state["legacyLogin"] = bool(db.execute("SELECT 1 FROM qso_login WHERE owner=?",
                                                        (access.digest(token),)).fetchone())
        return web.json_response({"enabled": True, **ACCESS.public, **state})
    if req.headers.get("Origin") != "http://" + req.host or req.content_type != "application/json":
        raise web.HTTPForbidden()
    if req.path in ("/access/link-phone", "/access/unlink-phone"):
        if not AUTO_LOGIN or not ACCESS.voip_number:
            raise web.HTTPForbidden()
        try:
            phone = enrollment.telephone(ACCESS, token, enabled=req.path == "/access/link-phone")
        except Problem as exc:
            return web.json_response({"error": str(exc)}, status=409)
        if not phone:
            raise web.HTTPForbidden()
        return web.json_response(phone)
    if req.path == "/access/remove-login":
        if not ACCESS.remember or ACCESS.state(token)["status"] != "approved":
            raise web.HTTPForbidden()
        enrollment.status(ACCESS, token, delete=True)
        return web.json_response({"ok": True})
    if req.path == "/access/forget":
        ACCESS.forget(token)
        response = web.json_response({"status": "new"})
        response.del_cookie(access.COOKIE)
        return response
    try:
        data = await req.json()
        token, state = ACCESS.request(token, data.get("callsign") if isinstance(data, dict) else None)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    response = web.json_response(state)
    response.set_cookie(access.COOKIE, token, httponly=True, samesite="Strict",
                        path="/", max_age=400 * 86400)
    return response


async def station(request):
    check_origin(request)
    remote = via_tunnel(request)
    otp_session = request.path == "/otp-session"
    if otp_session and not (remote and AUTO_LOGIN and ACCESS and ACCESS.remember):
        raise web.HTTPForbidden()
    if remote and REQUIRE_OTP and not otp_session:
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=30, max_msg_size=131072, compress=False)
    await ws.prepare(request)
    ws[ONBOARDING] = request.query.get("setup", "")
    try:
        if busy.locked():
            raise Problem("Station in use. Try again later.")
        if remote and ACCESS is None:
            await remote_session(ws)
        else:
            async with busy:
                if remote:
                    token = request.cookies.get(access.COOKIE, "")
                    if ACCESS.state(token, consume=True)["status"] != "approved":
                        raise Problem("Request approval before connecting.")
                    if otp_session:
                        if ws[ONBOARDING] not in ("include", "exclude"):
                            raise Problem("Confirm your licence first.")
                        message = await ws.receive(timeout=8)
                        if message.type != WSMsgType.TEXT or len(message.data) > 6:
                            raise Problem("Enter a six-digit authenticator code.")
                        ws[LOGIN_TOKEN] = (token, enrollment.authorize(ACCESS, token, message.data))
                if request.query.get("login"):
                    raise Problem("Reload WebDV to use authenticator sign-in.")
                if remote:
                    await fresh_session(ws, remote=True)
                else:
                    await fresh_session(ws)
    except Exception as exc:
        logging.warning("Session ended (%s)", type(exc).__name__)
        if isinstance(exc, Problem):
            msg = str(exc)
        elif isinstance(exc, TimeoutError):
            msg = "The station took too long to respond. Check Android and retry."
        else:
            msg = "Headless station unavailable. Check station status."
        if not ws.closed:
            try:
                await ws.send_json({"error": msg})
            except ConnectionError:
                pass
    finally:
        await ws.close()
    return ws


@web.middleware
async def protect(req, handler):
    if via_tunnel(req):
        if "http://" + req.host not in tunnel_origins():
            raise web.HTTPForbidden()
    elif req.host not in {o.split("://")[-1] for o in ORIGINS}:
        raise web.HTTPForbidden()
    response = await handler(req)
    if not response.prepared:
        response.headers.update(
            {
                "Content-Security-Policy": "default-src 'self'; connect-src 'self' ws://"
                + req.host
                + " wss://"
                + req.host
                + "; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'",
                "Permissions-Policy": "camera=(), microphone=(self), geolocation=()",
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            }
        )
    return response


async def index(req):
    return web.FileResponse(ROOT / "index.html")


async def status(req):
    return web.json_response({"busy": busy.locked()})


async def health(req):
    try:
        state = await HEADLESS.availability() if HEADLESS else "offline"
    except (TimeoutError, ClientError, OSError, ValueError):
        state = "offline"
    if busy.locked():
        state = "occupied"
    return web.json_response({"http": "ok", "busy": state == "occupied",
                              "standby": state, "ready": state == "ready",
                              "approval_required": via_tunnel(req)})


def build():
    app = web.Application(middlewares=[protect])
    if os.getenv("RELAY_TELEPHONE") == "1":
        if not (AUTO_LOGIN and ACCESS and ACCESS.voip_number and ACCESS.remember):
            raise RuntimeError("Enable telephone enrollment before starting SIP")
        from voip.runtime import lifecycle
        app.cleanup_ctx.append(lifecycle(ACCESS, busy, os.environ["HEADLESS_URL"].rstrip("/"),
                                         os.environ["HEADLESS_TOKEN"]))
    app.router.add_get("/", index)
    app.router.add_get("/status", status)
    app.router.add_get("/health", health)
    app.router.add_get("/access", browser_access)
    app.router.add_post("/access/request", browser_access)
    app.router.add_post("/access/forget", browser_access)
    app.router.add_get("/audio-status", audio_status)
    app.router.add_get("/voice", operator_voice)
    app.router.add_get("/otp-session", station)
    app.router.add_post("/access/link-phone", browser_access)
    app.router.add_post("/access/unlink-phone", browser_access)
    app.router.add_post("/access/remove-login", browser_access)
    app.router.add_get("/session", station)
    app.router.add_static("/", ROOT)
    return app


if __name__ == "__main__":
    if len(sys.argv) > 1 and ACCESS is not None:
        try:
            print(ACCESS.command(sys.argv[1:]))
        except ValueError as exc:
            sys.exit(str(exc))
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] == "approve":
        approve(sys.argv[2])
        print("Approved one WebDV request")
        sys.exit(0)
    if len(sys.argv) > 1:
        sys.exit("Start the HAMNET profile to manage authorizations")
    if HEADLESS is None:
        sys.exit("Set HEADLESS_URL and HEADLESS_TOKEN")
    os.umask(0o007)
    for pattern in ("pending-*", "approved-*"):
        for stale in APPROVALS.glob(pattern):
            stale.unlink(missing_ok=True)
    web.run_app(
        build(),
        path="/run/relay/owned/app.sock",
        access_log=None,
        handler_cancellation=True,
    )
