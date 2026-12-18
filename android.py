"""Only fixed commands to the existing Cuttlefish ADB server. No user-supplied shell."""

import asyncio as a
import os
import re
import xml.etree.ElementTree as ET


class Problem(Exception):
    pass


PKG = "com.qsoone.qso_one"
SERIAL = "127.0.0.1:6520"


async def _adb(service, seconds, *, limit=8 * 1024 * 1024, payload=None):
    async with a.timeout(seconds):
        reader, writer = await a.open_connection("127.0.0.1", 5037)
        try:
            for request in (f"host:transport:{SERIAL}", service):
                b = request.encode()
                writer.write(f"{len(b):04x}".encode() + b)
                await writer.drain()
                if await reader.readexactly(4) != b"OKAY":
                    raise Problem(
                        "ADB cannot reach Android. Check adb devices inside relay-android."
                    )
            if payload is not None:
                writer.write(payload)
                await writer.drain()
            data = bytearray()
            while chunk := await reader.read(65536):
                data.extend(chunk)
                if len(data) > limit:
                    raise Problem("Android response exceeded the size limit.")
            return bytes(data)
        finally:
            writer.close()


async def shell(cmd, seconds=12):
    return (await _adb("shell:" + cmd, seconds)).decode("utf8", "replace").strip()


async def screen_png():
    # ADB exec-out returns binary data without terminal newline conversion.
    data = await _adb("exec:screencap -p", 12)
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or not data.endswith(b"IEND\xaeB`\x82"):
        raise Problem("Could not capture the Android display. Check ADB screencap.")
    return data


def next_step(xml):
    # Act only on exact, English QSO One onboarding choices, never on a credential field.
    start = xml.find("<hierarchy")
    end = xml.rfind("</hierarchy>")
    if start < 0 or end < start:
        return None
    root = ET.fromstring(xml[start : end + 12])
    choices = {}
    for node in root.iter("node"):
        if node.get("package") != PKG or node.get("enabled") != "true":
            continue
        if node.get("password") == "true" or node.get("class", "").endswith("EditText"):
            return None
        name = (node.get("text") or node.get("content-desc") or "").strip().lower()
        if name not in ("later", "get started", "sign in", "log in", "login"):
            continue
        if not (
            node.get("clickable") == "true" or node.get("class", "").endswith("Button")
        ):
            continue
        bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
        if bounds:
            x, y, r, b = map(int, bounds.groups())
            if r > x and b > y:
                choices[name] = ((x + r) // 2, (y + b) // 2)
    for name in ("later", "get started", "sign in", "log in", "login"):
        if name in choices:
            return name, choices[name]


async def prepare(notify):
    await notify("Checking Android")
    try:
        for _ in range(10):
            if await shell("getprop sys.boot_completed") == "1":
                break
            await a.sleep(1)
        else:
            raise Problem("Android is still starting. Try again shortly.")
        await shell("input keyevent KEYCODE_WAKEUP")
        await shell("wm dismiss-keyguard")
        await notify("Opening QSO One")
        result = await shell(f"am start -W -n {PKG}/.MainActivity", 30)
        if "Error" in result or "Exception" in result:
            raise Problem("QSO One could not start. Check the APK in Cuttlefish.")
    except (OSError, a.IncompleteReadError):
        raise Problem(
            "ADB is unavailable. Run the ADB reconnect command in the guide."
        ) from None
    if os.getenv("RELAY_DIALOG_PROBE") == "1":
        return  # Leave onboarding to the operator during a diagnostic session.
    await notify("Preparing your screen")
    seen = set()
    for _ in range(3):
        try:
            await a.sleep(0.6)
            xml = await shell(
                """umask 077
f=$(mktemp /data/local/tmp/relay.XXXXXX) || exit 1
trap 'rm -f "$f"' EXIT
uiautomator dump "$f" >/dev/null 2>&1 && cat "$f" """,
                6,
            )
            step = next_step(xml)
            if not step or step[0] in seen:
                break
            name, (x, y) = step
            seen.add(name)
            if PKG not in await shell("dumpsys window | grep mCurrentFocus"):
                break
            await shell(f"input tap {x} {y}")
        except (ET.ParseError, TimeoutError, OSError, Problem):
            break
