import unittest
from unittest.mock import AsyncMock, Mock, patch
from xml.etree import ElementTree as ET

import access
import android
import enrollment
import station
import test_access


def page(email="", focus=-1, secret=True):
    root = ET.Element("hierarchy")
    def add(kind, label, **extra):
        ET.SubElement(root, "node", {"package": android.PKG, "class": kind, "text": label,
                      "clickable": "true", "enabled": "true", "bounds": "[10,10][50,40]", **extra})
    add("View", "Email")
    add("EditText", email, password="false", focused=str(focus == 0).lower())
    add("View", "Password")
    add("EditText", "", password=str(secret).lower(), focused=str(focus == 1).lower())
    for button in ("Show password", "Forgot password?", "Sign in to your account"):
        add("Button", button)
    return android.login_form(ET.tostring(root, encoding="unicode"))


class Login(unittest.IsolatedAsyncioTestCase):
    async def test_one_sign_in(self):
        email = "test@example.invalid"
        keyboard = AsyncMock(return_value=True)
        with (patch.object(android, "form_xml", return_value='<hierarchy><node package="com.qsoone.qso_one"/></hierarchy>'),
              patch.object(android, "login_screen", side_effect=[
                page(), page(focus=0), page(email), page(email, 1), page(email)]),
              patch.object(android, "shell", return_value=" u0 com.qsoone.qso_one/.MainActivity") as shell,
              patch.object(android.a, "sleep")):
            await android.sign_in(lambda: [email, "test!"], keyboard, AsyncMock())
        self.assertEqual([x.args[0]["text"] for x in keyboard.await_args_list], [email, "test!"])
        self.assertEqual(sum("input tap" in x.args[0] for x in shell.await_args_list), 3)

    async def test_slow_form_and_partial_snapshots(self):
        email = "test@example.invalid"
        keyboard = AsyncMock(return_value=True)
        clean = '<hierarchy><node package="com.qsoone.qso_one"/></hierarchy>'
        with (patch.object(android, "form_xml", side_effect=["", clean, clean]),
              patch.object(android, "login_screen", side_effect=[
                None, page(), page(), page(focus=0), page(), page(email),
                None, page(email, 1), page(email)]),
              patch.object(android, "shell", return_value=" u0 com.qsoone.qso_one/.MainActivity") as shell,
              patch.object(android.a, "sleep")):
            await android.sign_in(lambda: [email, "test!"], keyboard, AsyncMock())
        self.assertEqual(keyboard.await_count, 2)
        self.assertEqual(sum("input tap" in x.args[0] for x in shell.await_args_list), 3)

    async def test_focus_transition_after_submission(self):
        app = " u0 com.qsoone.qso_one/.MainActivity"
        clean = '<hierarchy><node package="com.qsoone.qso_one"/></hierarchy>'
        with (patch.object(android, "form_xml", return_value=clean) as dump,
              patch.object(android, "shell", side_effect=[
                  app, app, app, "mCurrentFocus=null", app, app, app, app]) as shell,
              patch.object(android.a, "sleep")):
            await android.wait_after_submit()
        self.assertEqual(dump.await_count, 4)
        self.assertTrue(all(c.args[0].startswith("dumpsys ") for c in shell.await_args_list))

    async def test_blocked_after_submission(self):
        with (patch.object(android, "form_xml") as dump,
              patch.object(android, "shell", return_value=" u0 com.android.permissioncontroller/.Foo"),
              patch.object(android.a, "sleep")):
            with self.assertRaisesRegex(android.Problem, "Permission controller"):
                await android.wait_after_submit()
        dump.assert_not_awaited()

    async def test_overlay_blocks_sharing(self):
        xml = ('<hierarchy><node package="com.qsoone.qso_one"/>'
               '<node package="other" clickable="true"/></hierarchy>')
        with (patch.object(android, "form_xml", return_value=xml),
              patch.object(android, "shell", return_value=" u0 com.qsoone.qso_one/.MainActivity"),
              patch.object(android.a, "sleep")):
            with self.assertRaisesRegex(android.Problem, "Obscured screen"):
                await android.wait_after_submit()

    def test_private_errors(self):
        with self.assertLogs(level="WARNING") as logs:
            error = station.login_failure(android.Problem("sensitive-example"), "email")
        self.assertNotIn("sensitive-example", str(error) + str(logs.output))
        self.assertIn("email", str(error))

    async def test_unrecognized_form_or_focus(self):
        load = Mock()
        self.assertIsNone(page(secret=False))
        with (patch.object(android, "login_screen", side_effect=[None] * 4 + [page()] + [page(focus=1)] * 3),
              patch.object(android, "shell", return_value=" u0 com.qsoone.qso_one/.MainActivity"),
              patch.object(android.a, "sleep")):
            with self.assertRaises(android.Problem):
                await android.sign_in(load, AsyncMock(), AsyncMock())
            with self.assertRaises(android.Problem):
                await android.sign_in(load, AsyncMock(), AsyncMock())
        load.assert_not_called()


import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.twofactor.totp import TOTP


def browser_reply(doc):
    # Execute the actual offline page logic against a synthetic account using Node Web Crypto.
    script = doc.decode().split("<script>")[-1].split("</script>")[0].rsplit("init();", 1)[0]
    js = script + """
(async()=>{
  const secret = bytes("12345678901234567890");
  if (await totp(secret,59000)!=="287082") throw Error("TOTP vector");
  const reply=await encryptRecord({tag:cfg.tag,call:cfg.call,email:"one@example.invalid",
    password:"test word",seed:base32(secret)});
  process.stdout.write(reply);
})();"""
    return subprocess.check_output(["node", "--experimental-global-webcrypto", "-e", js])


@unittest.skipUnless(shutil.which("node"), "requires Node 20+")
class Storage(unittest.TestCase):
    setUp = test_access.RegistryTests.setUp

    def test_roundtrip(self):
        self.enterContext(patch.object(enrollment,"KEY",Path(self.db).parent / "key"))
        token, state = self.store.request("", "CT1ABC")
        self.store.command(["approve",state["code"]])
        tag = access.digest(token)[:16]
        doc = enrollment.issue(self.store, tag, "CT1ABC")
        self.assertNotIn(b"PRIVATE KEY", doc)
        reply = browser_reply(doc)
        self.assertNotIn(b"test word",reply)
        fp = hashlib.sha256(reply).hexdigest()[:32]
        with self.assertRaises(ValueError):
            enrollment.accept(self.store,tag,reply,"0"*32)
        enrollment.accept(self.store,tag,reply,fp)
        with self.assertRaises(ValueError):
            enrollment.accept(self.store,tag,reply,fp)
        self.assertNotIn(b"test word",self.db.read_bytes())
        now = int(time.time())+60
        gen = TOTP(b"12345678901234567890",6,hashes.SHA1(),30)
        with patch("time.time",return_value=now):
            code = gen.generate(now).decode()
            revision = enrollment.authorize(self.store,token,code)
            self.assertEqual(enrollment.credentials(self.store,token,revision)[1],"test word")
            with self.assertRaises(android.Problem):
                enrollment.authorize(self.store,token,code)
            for _ in range(4):
                with self.assertRaises(android.Problem):
                    enrollment.authorize(self.store,token,"bad")
        with patch("time.time",return_value=now+30):
            with self.assertRaisesRegex(android.Problem,"locked"):
                enrollment.authorize(self.store,token,gen.generate(now+30).decode())
        self.store.forget(token)
        with self.assertRaises(android.Problem):
            enrollment.credentials(self.store,token,revision)


class API(test_access.AioHTTPTestCase):
    get_application = test_access.AccessTests.get_application
    host = test_access.AccessTests.host
    headers = test_access.AccessTests.headers

    async def test_contact_for_approved_browser_only(self):
        self.enterContext(patch.object(station, "AUTO_LOGIN", True))
        self.store.enrollment_email = "operator@example.org"
        token, state = self.store.request("", "CT1ABC")
        headers = dict(self.headers, Cookie=access.COOKIE + "=" + token)
        async def info():
            return await (await self.client.get("/access", headers=headers)).json()
        self.assertNotIn("operator@example.org", str(await info()))
        self.store.command(["approve",state["code"]])
        self.assertEqual((await info())["enrollmentEmail"], "operator@example.org")
        self.store.forget(token)
        self.assertNotIn("operator@example.org", str(await info()))

    async def test_login(self):
        self.enterContext(patch.object(station,"AUTO_LOGIN",True))
        token, state = self.store.request("", "CT1ABC")
        self.store.command(["approve",state["code"]])
        headers = dict(self.headers, Cookie=access.COOKIE + "=" + token)
        result = await self.client.post("/access/save-login",headers=headers,json={})
        self.assertIn(result.status,(404,405))
        with patch.object(station,"fresh_session") as start:
            async with await self.client.ws_connect("/otp-session?setup=exclude",headers=headers) as ws:
                await ws.send_str("123456")
                self.assertIn("error",await ws.receive_json())
            start.assert_not_awaited()
            with patch.object(enrollment,"authorize",return_value=b"rev") as verify:
                async with await self.client.ws_connect("/otp-session?setup=exclude",headers=headers) as ws:
                    await ws.send_str("123456")
                    await ws.receive()
                verify.assert_called_once_with(self.store,token,"123456")
                self.assertEqual(start.await_args.args[0][station.LOGIN_TOKEN],(token,b"rev"))
            with patch.object(station,"REQUIRE_OTP",True):
                self.assertEqual((await self.client.get("/session",headers=headers)).status,403)


class PermissionHandoff(unittest.IsolatedAsyncioTestCase):
    focus = ("mCurrentFocus=Window{73144ae u0 com.android.permissioncontroller/"
             "com.android.permissioncontroller.permission.ui.GrantPermissionsActivity}")
    dialog = '<node package="com.android.permissioncontroller" clickable="true"/>'

    async def test_real_grant_window_hands_off_without_input(self):
        xml = ('<displays>' + self.dialog + '<node package="com.qsoone.qso_one"/>'
               '<node package="com.android.systemui" clickable="true"/></displays>')
        with (patch.object(android, "shell", return_value=self.focus) as shell,
              patch.object(android, "form_xml", return_value=xml) as dump,
              patch.object(android.a, "sleep")):
            await android.wait_after_submit()
        self.assertEqual(dump.await_count, 2)
        self.assertTrue(all(c.kwargs == {"windows": True} for c in dump.await_args_list))
        self.assertTrue(all(c.args[0].startswith("dumpsys ") for c in shell.await_args_list))

    async def test_permission_over_login_stays_private(self):
        xml = ('<displays>' + self.dialog +
               '<node package="com.qsoone.qso_one" password="true"/></displays>')
        with (patch.object(android, "shell", return_value=self.focus),
              patch.object(android, "form_xml", return_value=xml),
              patch.object(android.a, "sleep")):
            with self.assertRaisesRegex(android.Problem, "Sign-in not confirmed"):
                await android.wait_after_submit()

    async def test_app_and_dialog_do_not_count_as_two_stable_reads(self):
        app = " u0 com.qsoone.qso_one/.MainActivity"
        with (patch.object(android, "shell", side_effect=[app, app] + [self.focus]*4),
              patch.object(android, "form_xml", side_effect=[
                  '<node package="com.qsoone.qso_one"/>', self.dialog, self.dialog]) as dump,
              patch.object(android.a, "sleep")):
            await android.wait_after_submit()
        self.assertEqual(dump.await_count, 3)

    async def test_real_window_layout(self):
        def window(focused, nodes):
            return f'<window focused="{focused}"><hierarchy>{nodes}</hierarchy></window>'
        other = '<node package="com.android.launcher3" clickable="true"/>'
        password = '<node package="com.qsoone.qso_one" password="true"/>'
        for front, back, failure in [
            (self.dialog, other, None),
            ('<node package="com.qsoone.qso_one"/>', other, None),
            (other, self.dialog, "Unverified permission window"),
            (self.dialog, password + other, "Sign-in not confirmed"),
        ]:
            xml = ('<displays><display id="0">' + window("false", back)
                   + window("true", front) + '</display></displays>')
            with (self.subTest(front=front, back=back),
                  patch.object(android, "shell", return_value=self.focus),
                  patch.object(android, "form_xml", return_value=xml),
                  patch.object(android.a, "sleep")):
                if failure:
                    with self.assertRaisesRegex(android.Problem, failure):
                        await android.wait_after_submit()
                else:
                    await android.wait_after_submit()

    async def test_missing_focus_root_uses_active_dump(self):
        windows = '<displays><display><window focused="true"/></display></displays>'
        with (patch.object(android, "shell", return_value=self.focus),
              patch.object(android, "form_xml", side_effect=[windows, self.dialog] * 2) as dump,
              patch.object(android.a, "sleep")):
            await android.wait_after_submit()
        self.assertEqual(dump.await_count, 4)
