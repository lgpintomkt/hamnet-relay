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


def next_step(xml, licensed=False, private=None):
    """Match one observed QSO One screen. Never interact with a form."""
    start, end = xml.find("<hierarchy"), xml.rfind("</hierarchy>")
    if start < 0 or end < start:
        return None
    root = ET.fromstring(xml[start:end + 12])
    titles, buttons, switches = set(), {}, []
    for node in root.iter("node"):
        kind = node.get("class", "").split(".")[-1]
        if kind == "EditText" or node.get("password") == "true" or node.get("editable") == "true":
            return None
        if node.get("package") != PKG:
            if node.get("clickable") == "true":
                return None
            continue
        label = (node.get("text") or node.get("content-desc") or "").strip()
        if kind == "Button":
            if label in buttons:
                return None
            buttons[label] = node
        elif kind == "Switch":
            switches.append(node)
        elif kind == "View" and label:
            titles.add(label)
    name = None
    if "Update available" in titles and buttons.keys() == {"Later", "Open download page"}:
        name = "Later"
    elif {"QSO One", "Amateur radio, reimagined."} <= titles and buttons.keys() == {"Get Started"}:
        name = "Get Started"
    elif (licensed and "Are you a licensed amateur radio operator?" in titles
          and buttons.keys() == {"Yes, I'm licensed", "No, not yet"}):
        name = "Yes, I'm licensed"
    elif (private is not None and {"Diagnostics", "Include my callsign and account"} <= titles
          and buttons.keys() == {"Privacy policy", "Continue"} and len(switches) == 1):
        switch = switches[0]
        if switch.get("checkable") != "true" or switch.get("checked") not in {"true", "false"}:
            return None
        checked = switch.get("checked") == "true"
        name = "Continue" if checked != private else ("Exclude callsign" if private else "Include callsign")
    if not name or (switches and name not in ("Exclude callsign", "Include callsign", "Continue")):
        return None
    target = switches[0] if name.endswith("callsign") else buttons[name]
    if target.get("enabled") != "true" or target.get("clickable") != "true":
        return None
    bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", target.get("bounds", ""))
    if bounds:
        x, y, r, b = map(int, bounds.groups())
        if r > x and b > y:
            return name.lower(), ((x + r) // 2, (y + b) // 2)


async def prepare(notify, *, licensed=False, private=None):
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
    deadline = a.get_running_loop().time() + 26
    seen = set()
    retries = 2
    for _ in range(8):
        try:
            if a.get_running_loop().time() >= deadline:
                break
            await a.sleep(0.6)
            xml = await shell(
                """umask 077
f=$(mktemp /data/local/tmp/relay.XXXXXX) || exit 1
trap 'rm -f "$f"' EXIT
uiautomator dump "$f" >/dev/null 2>&1 && cat "$f" """,
                6,
            )
            step = next_step(xml, licensed, private)
            if not step or step[0] in seen:
                # A previous screen may still be visible during a transition.
                # Never tap it twice or poll an editable form.
                if (licensed and retries and "EditText" not in xml
                        and (step or "<hierarchy" not in xml or "<node" not in xml
                             or 'clickable="true"' not in xml)):
                    retries -= 1
                    continue
                break
            name, (x, y) = step
            seen.add(name)
            focus = await shell("dumpsys window | grep mCurrentFocus", 3)
            if not re.search(r"\s" + re.escape(PKG) + "/", focus):
                break
            if name == "yes, i'm licensed":
                await notify("Confirming your licence in QSO One")
            elif name == "exclude callsign":
                await notify("Turning off callsign and account reporting")
            elif name == "include callsign":
                await notify("Including callsign and account in diagnostics")
            elif name == "continue":
                await notify("Applying your diagnostics choice")
            await shell(f"input tap {x} {y}", 3)
        except (ET.ParseError, TimeoutError, OSError, Problem, a.IncompleteReadError):
            break


def login_form(xml):
    """Match the observed English sign-in page, excluding registration and popups."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    fields, submit, labels = [], [], set()
    for node in root.iter("node"):
        kind = node.get("class", "").split(".")[-1]
        if node.get("package") != PKG:
            if node.get("clickable") == "true":
                return None
            continue
        if kind == "EditText":
            fields.append(node)
            continue
        label = (node.get("text") or node.get("content-desc") or "").strip()
        labels.add(label)
        if kind == "Button":
            if label == "Sign in to your account":
                submit.append(node)
            elif label not in {"Sign In", "Sign Up", "Show password", "Forgot password?"}:
                return None
    if (len(submit) != 1 or [n.get("password") for n in fields] != ["false", "true"]
            or not {"Email", "Password", "Forgot password?", "Show password"} <= labels):
        return None
    return fields + submit


def target(node):
    bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
    if not bounds or node.get("clickable") != "true" or node.get("enabled") != "true":
        raise Problem("Unavailable control")
    x, y, r, b = map(int, bounds.groups())
    if x >= r or y >= b:
        raise Problem("Invisible control")
    return (x + r) // 2, (y + b) // 2


async def form_xml(*, windows=False):
    option = "--windows " if windows else ""
    return await shell(f"""umask 077
f=$(mktemp /data/local/tmp/relay.XXXXXX) || exit 1
trap 'rm -f "$f"' EXIT
uiautomator dump {option}"$f" >/dev/null 2>&1 && cat "$f" """, 6)


async def login_screen():
    return login_form(await form_xml())


async def verify_focus():
    focus = await shell("dumpsys window | grep mCurrentFocus", 3)
    if not re.search(r"\s" + re.escape(PKG) + "/", focus):
        raise Problem("App lost focus")


async def wait_form(check, reason, attempts=3):
    """Retry reads only. Never replay a tap, text input or submission."""
    for attempt in range(attempts):
        if attempt:
            await a.sleep(.45)
        try:
            form = await login_screen()
        except TimeoutError:
            if attempt + 1 == attempts:
                raise
            continue
        if form and check(form):
            return form
    raise Problem(reason)


async def sign_in(load, keyboard, notify):
    form = await wait_form(lambda f: True, "Unexpected login screen", 4)
    for index, name in enumerate(("Email", "Password")):
        await notify("Entering QSO One " + name.lower())
        field = form[index]
        if field.get("text", "").strip() not in ("", name):
            raise Problem("Field not empty")
        x, y = target(field)
        await verify_focus()
        await shell(f"input tap {x} {y}", 3)
        await a.sleep(.3)
        form = await wait_form(lambda f: f[index].get("focused") == "true",
                               name + " focus")
        if form[index].get("text", "").strip() not in ("", name):
            raise Problem("Field not empty")
        credentials = load()
        if index and form[0].get("text") != credentials[0]:
            raise Problem("Email mismatch")
        await verify_focus()
        if not await keyboard({"text": credentials[index]}):
            raise Problem(name + " input")
        await a.sleep(.25)
        if "mInputShown=true" in await shell("dumpsys input_method | grep mInputShown", 3):
            await verify_focus()
            await shell("input keyevent KEYCODE_BACK", 3)
            await a.sleep(.3)
        form = await wait_form(lambda f: f[0].get("text") == credentials[0],
                               name + " readback")
        del credentials
    x, y = target(form[2])
    await verify_focus()
    await shell(f"input tap {x} {y}", 3)
    await notify("Waiting for the QSO One login form to close")
    await wait_after_submit()


def focus_problem(focus):
    # Never emit raw window titles, package names, labels or XML.
    if not focus.strip() or "mCurrentFocus=null" in focus:
        return "Window transition"
    if re.search(r"\s" + re.escape(PKG) + "/", focus):
        return None
    if "permissioncontroller" in focus.lower():
        return "Permission controller"
    if "autofill" in focus.lower() or "credential" in focus.lower():
        return "Credential window"
    if "com.android.systemui" in focus or "com.android.launcher" in focus:
        return "System window"
    return "Other window"


GRANT_WINDOW = re.compile(
    r"\s(?P<pkg>com\.(?:google\.)?android\.permissioncontroller)/"
    r"(?:com\.(?:google\.)?android\.permissioncontroller)?"
    r"\.permission\.ui\.GrantPermissionsActivity(?=[}\s]|$)"
)


def permission_foreground(tree):
    """Only the focused window owns the prompt. Keep other windows for the credential scan."""
    windows = list(tree.iter("window"))
    if not windows:
        return list(tree.iter("node"))
    focused = [w for w in windows if w.get("focused") == "true"]
    if len(focused) != 1:
        return []
    return focused[0].findall("./hierarchy//node")


def permission_owner(nodes, controller):
    # Permission UI may report the requesting package in accessibility nodes.
    # This is only used with a verified GrantPermissionsActivity window.
    trusted = {controller, PKG, "com.android.systemui"}
    return (any(n.get("package") in (controller, PKG) for n in nodes)
            and not any(n.get("clickable") == "true" and n.get("package") not in trusted
                        for n in nodes))


async def wait_after_submit():
    # A window change can occur between a UI dump and dumpsys. Require
    # matching foreground checks around each of two consecutive clean dumps.
    check = "dumpsys window | grep mCurrentFocus"
    previous = None
    reason = "Sign-in not confirmed"
    for _ in range(12):
        await a.sleep(.65)
        try:
            focus = await shell(check, 3)
            grant = GRANT_WINDOW.search(focus)
            blocked = focus_problem(focus)
            if blocked and not grant:
                reason = blocked
                previous = None
                continue
            # A permission dialog can cover another window. Inspect all accessible
            # windows before handoff, without tapping or choosing a permission.
            xml = await form_xml(windows=True) if grant else await form_xml()
            tree = ET.fromstring(xml)
            nodes = list(tree.iter("node"))
            if grant:
                foreground = permission_foreground(tree)
                if not foreground:
                    # Some Android builds omit the focused root in --windows.
                    # Inspect the active UI separately, keeping both scans.
                    foreground = list(ET.fromstring(await form_xml()).iter("node"))
                    nodes.extend(foreground)
            if await shell(check, 3) != focus:
                reason = "Window transition"
                previous = None
                continue
        except (ET.ParseError, TimeoutError):
            reason = "Screen unavailable"
            previous = None
            continue
        if grant:
            if not permission_owner(foreground, grant["pkg"]):
                reason = "Unverified permission window"
                previous = None
                continue
        elif not any(n.get("package") == PKG for n in nodes) or any(
                n.get("package") != PKG and n.get("clickable") == "true" for n in nodes):
            reason = "Obscured screen"
            previous = None
            continue
        if any(n.get("password") == "true" or n.get("editable") == "true" or
               n.get("class", "").endswith("EditText") or
               (n.get("text") or n.get("content-desc")) in {"Show password", "Sign in to your account"}
               for n in nodes):
            reason = "Sign-in not confirmed"
            previous = None
            continue
        if previous == focus:
            return
        previous = focus
        reason = "Screen unstable"
    raise Problem(reason)
