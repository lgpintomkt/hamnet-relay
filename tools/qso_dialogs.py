"""Inspect a fresh QSO One onboarding session without sending input."""
import json
import re
import subprocess
import xml.etree.ElementTree as ET

PKG = "com.qsoone.qso_one"
DUMP = """umask 077
f=$(mktemp /data/local/tmp/dialog.XXXXXX) || exit 1
trap 'rm -f "$f"' EXIT
uiautomator dump "$f" >/dev/null 2>&1 && cat "$f" """


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=16).strip()


def summarize(xml):
    root = ET.fromstring(xml)
    rows = []
    fields = []
    submit = 0
    for node in root.iter("node"):
        kind = node.get("class", "").split(".")[-1]
        app = node.get("package", "")
        if kind == "EditText" or node.get("password") == "true" or node.get("editable") == "true":
            fields.append((app, node.get("password")))
            continue
        label = (node.get("text") or node.get("content-desc") or "").strip()
        if app == PKG and kind == "Button" and label == "Sign in to your account":
            submit += 1
        if not label and node.get("clickable") != "true":
            continue
        label = re.sub(r"\S+@\S+", "[email]", label)
        rows.append([app, kind, label[:220], node.get("clickable"), node.get("enabled")])
    if fields:
        if fields == [(PKG, "false"), (PKG, "true")] and submit == 1:
            return "QSO One login form detected. No form text printed.", True
        return "Editable or protected field detected. No screen text printed.", True
    return json.dumps(rows, ensure_ascii=False, indent=1), False


def main():
    cid = docker("inspect", "-f",
                 '{{.Id}} {{.State.Running}} {{index .Config.Labels "org.hamnet-relay.disposable"}}',
                 "hamnet-relay-disposable")
    if not re.fullmatch(r"[a-f0-9]{64} true true", cid):
        raise SystemExit("Expected the running disposable relay container.")
    print("Use only on a fresh startup before entering any personal data.")
    print("Each capture prints visible labels. Review them before sharing.")
    for i in range(1, 11):
        if input("Enter to inspect the current screen, q to quit: ").strip():
            return
        xml = docker("exec", cid.split()[0], "/relay-base/bin/adb", "-s",
                     "127.0.0.1:6520", "shell", DUMP)
        try:
            report, stop = summarize(xml)
        except ET.ParseError:
            print("No stable screen. Wait and retry.")
            continue
        print("Screen", i, report)
        if stop:
            return
        print("Handle this dialog yourself in the browser, then capture the next one.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.SubprocessError, KeyboardInterrupt, EOFError):
        raise SystemExit("Capture ended. Check that the original session is still running.")
