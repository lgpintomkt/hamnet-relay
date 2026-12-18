import unittest
from unittest.mock import AsyncMock, Mock, patch
from xml.etree import ElementTree as ET

import access
import android
import profiles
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
        with (patch.object(android, "login_screen", side_effect=[
                page(), page(focus=0), page(email), page(email, 1), page(email)]),
              patch.object(android, "shell", return_value=" u0 com.qsoone.qso_one/.MainActivity") as shell,
              patch.object(android.a, "sleep")):
            await android.sign_in(lambda: [email, "test!"], keyboard, AsyncMock())
        self.assertEqual([x.args[0]["text"] for x in keyboard.await_args_list], [email, "test!"])
        self.assertEqual(sum("input tap" in x.args[0] for x in shell.await_args_list), 3)

    async def test_unrecognized_form_or_focus(self):
        load = Mock()
        self.assertIsNone(page(secret=False))
        with (patch.object(android, "login_screen", side_effect=[None, page(), page(focus=1)]),
              patch.object(android, "shell", return_value=" u0 com.qsoone.qso_one/.MainActivity"),
              patch.object(android.a, "sleep")):
            await android.sign_in(load, AsyncMock(), AsyncMock())
            with self.assertRaises(android.Problem):
                await android.sign_in(load, AsyncMock(), AsyncMock())
        load.assert_not_called()


class Storage(unittest.TestCase):
    setUp = test_access.RegistryTests.setUp

    def test_isolation_and_revocation(self):
        def approve():
            key, state = self.store.request("", "CT1ABC")
            self.store.command(["approve", state["code"]])
            return key
        token, other = approve(), approve()
        data = {"email": "test@example.invalid", "password": "special $%!&"}
        profiles.login(self.store, token, "save", data)
        self.assertFalse(profiles.login(self.store, other, "status"))
        self.assertEqual(profiles.login(self.store, token, "read"), list(data.values()))
        for value in data.values():
            self.assertNotIn(value.encode(), self.db.read_bytes())
        self.store.forget(token)
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM qso_login").fetchone()[0], 0)


class API(test_access.AioHTTPTestCase):
    get_application = test_access.AccessTests.get_application
    host = test_access.AccessTests.host
    headers = test_access.AccessTests.headers

    async def test_login_opt_in(self):
        self.enterContext(patch.object(station, "AUTO_LOGIN", True))
        token, state = self.store.request("", "CT1ABC")
        h = dict(self.headers, Cookie=access.COOKIE + "=" + token)
        data = {"email": "operator@example.invalid", "password": "special $%!&"}
        async def post():
            return await self.client.post("/access/save-login", headers=h, json=data)
        self.assertEqual((await post()).status, 403)
        self.store.command(["approve", state["code"]])
        self.assertEqual((await post()).status, 200)
        result = await (await self.client.get("/access", headers=h)).json()
        self.assertTrue(result["hasLogin"])
        self.assertNotIn(data["password"], str(result))
        with patch.object(station, "fresh_session") as start:
            for query, expected in [("?setup=exclude", None), ("?login=1", None),
                                    ("?setup=exclude&login=1", token)]:
                async with await self.client.ws_connect("/session" + query, headers=h) as ws:
                    await ws.receive()
                self.assertEqual(start.await_args.args[0].get(station.LOGIN_TOKEN), expected)
        await self.client.post("/access/remove-login", headers=h, json={})
        self.assertFalse(profiles.login(self.store, token, "status"))
