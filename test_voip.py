import asyncio
import base64
import json
import time
import unittest
from pathlib import Path
from unittest.mock import patch, Mock, AsyncMock

from aiohttp.test_utils import AioHTTPTestCase
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.twofactor.totp import TOTP

import access
import enrollment
import station
import test_access
from voip import gateway, identity
from voip.ivr import Call

ID = "237370235232"
ROUTES = [dict(network="dmr", provider="brandmeister", destination="visible_group", ptt=True)]


def dial(call, digits):
    for digit in digits:
        result = call.digit(digit)
    return result


class Speech(unittest.TestCase):
    def test_waiting_click_cadence(self):
        from voip.audio_demo import RATE, waiting_second
        second = waiting_second()
        self.assertEqual(len(second), RATE * 2)
        self.assertTrue(any(second[:640]))
        self.assertFalse(any(second[640:]))


    def test_piper_options(self):
        import argparse
        from voip import speech
        parser = argparse.ArgumentParser()
        speech.add_options(parser)
        self.assertEqual(parser.parse_args([]).length_scale, 1.22)
        args = parser.parse_args(["--lang", "pt", "--length-scale", "1.3"])
        self.assertEqual(speech.VOICES[args.lang], "pt_PT-tugão-medium")
        self.assertEqual(args.length_scale, 1.3)
        with self.assertRaises(argparse.ArgumentTypeError):
            speech.length("nan")

    def test_piper_reuses_model(self):
        import argparse
        import tempfile
        from voip import speech
        runtime, piper = Mock(), Mock()
        def synthesize(text, stream, syn_config):
            stream.setparams((1, 2, 22050, 0, "NONE", ""))
            stream.writeframes(bytes(100))
        piper.PiperVoice.return_value.synthesize_wav.side_effect = synthesize
        with tempfile.TemporaryDirectory() as folder, patch.dict(
                "sys.modules", {"onnxruntime": runtime, "piper_tts": piper}):
            model = Path(folder) / "sample.onnx"
            model.touch()
            Path(str(model) + ".json").write_text("{}")
            parser = argparse.ArgumentParser()
            speech.add_options(parser)
            render = speech.load_voice(parser, parser.parse_args(["--model", str(model)]))
            for text in ("Opções", "Listening"):
                self.assertTrue(render(text).startswith(b"RIFF"))
            runtime.InferenceSession.assert_called_once()
            self.assertEqual(piper.SynthesisConfig.call_args.kwargs["length_scale"], 1.22)


class Menu(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.verify = Mock(return_value=b"revision")
        self.call = Call(self.verify, ROUTES, trusted_number=ID, clock=lambda: self.now)

    def test_pairs(self):
        self.assertEqual(identity.decode(ID), "CR7CKE")
        self.assertEqual(identity.number("cr7cke"), ID)
        self.assertEqual(identity.number("CQ0ELX"), "237200325392")
        for char in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
            self.assertEqual(identity.decode(identity.number("0A"+char)), "0A"+char)
        for bad in ["☃", "000000", "994000", ID+"1", "+351"+ID, "１２３４５６"]:
            with self.assertRaises(ValueError):
                identity.decode(bad)
        with self.assertRaises(ValueError):
            identity.number("CR7CKE/P")

    def test_external(self):
        call = Call(self.verify, [])
        self.assertEqual(call.phase, "identify")
        self.assertEqual(dial(call, ID+"#"), "code")
        self.assertEqual(dial(call, "001234"), "consent")
        self.verify.assert_called_once_with(ID, "001234")
        self.assertEqual(dial(call, "21"), "unsupported")
        self.assertFalse(call.private)

    def test_failures(self):
        self.verify.side_effect = station.Problem("Private reason")
        self.assertEqual(dial(self.call, "123456"*3), "closed")
        self.assertFalse(self.call.buffer)
        self.assertIsNone(self.call.identifier)

    def connected(self):
        self.assertEqual(self.call.phase, "code")
        self.assertEqual(dial(self.call, "00123411268401#"), "connecting")
        self.assertTrue(self.call.private)
        self.assertEqual(self.call.connected(268401), "receiving")

    def test_no_delayed_keying(self):
        self.connected()
        self.assertEqual(dial(self.call, "*9"), "preparing_ptt")
        self.assertIsNone(self.call.digit("9"))
        self.assertEqual(dial(self.call, "#"), "releasing")
        self.assertEqual(self.call.prepared(268401), "closed")

    def test_ptt(self):
        self.connected()
        dial(self.call, "*9")
        self.assertEqual(self.call.prepared(268401), "ready_ptt")
        self.assertEqual(dial(self.call, "9"), "pressing")
        self.assertEqual(self.call.pressed(), "transmitting")
        self.assertEqual(dial(self.call, "#"), "releasing")
        self.call.released()
        self.assertEqual(dial(self.call, "*3"), "disconnecting")
        self.assertEqual(self.call.disconnected(), "network")

    def test_timeout(self):
        self.connected()
        dial(self.call, "*9")
        self.call.prepared(268401)
        self.now += 6
        self.assertEqual(self.call.tick(), "releasing")
        self.now += 4
        self.assertEqual(self.call.tick(), "closed")


class Phone(AioHTTPTestCase):
    get_application = test_access.AccessTests.get_application
    host = test_access.AccessTests.host
    headers = test_access.AccessTests.headers

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(patch.object(station, "AUTO_LOGIN", True))
        self.enterContext(patch.object(enrollment, "KEY", Path(self.store.database).with_name("key")))
        self.store.voip_number = "01234"
        self.token, state = self.store.request("", "CR7CKE")
        self.headers = dict(self.headers, Cookie=access.COOKIE+"="+self.token)
        self.store.command(["approve", state["code"]])
        self.seed = b"12345678901234567890"
        self.code = TOTP(self.seed, 6, hashes.SHA1(), 30).generate(int(time.time())).decode()

    def enroll(self):
        owner = access.digest(self.token)
        data = json.dumps(["test", "password", base64.b32encode(self.seed).decode()]).encode()
        record = enrollment.seal(enrollment.master(True), "login:", owner, data)
        with self.store.transaction() as db:
            db.execute("INSERT INTO enrollments(owner,record) VALUES (?,?)", (owner, record))

    async def test_link_and_revoke(self):
        async def link(headers):
            return await self.client.post("/access/link-phone", headers=headers, json={})
        self.assertEqual((await link(self.headers)).status, 409)
        self.enroll()
        self.assertEqual((await link(dict(self.headers, Origin="http://bad"))).status, 403)
        self.assertEqual(await (await link(self.headers)).json(),
                         dict(number="01234", id=ID, linked=True))
        revision = enrollment.authorize_phone(self.store, ID, self.code)
        with self.assertRaises(station.Problem):
            enrollment.authorize(self.store, self.token, self.code)
        self.store.forget(self.token)
        with self.assertRaises(station.Problem):
            enrollment.phone_credentials(self.store, ID, revision)

    async def test_web_code_is_consumed(self):
        self.enroll()
        enrollment.telephone(self.store, self.token, True)
        enrollment.authorize(self.store, self.token, self.code)
        with self.assertRaises(station.Problem):
            enrollment.authorize_phone(self.store, ID, self.code)
        enrollment.status(self.store, self.token, delete=True)
        self.assertFalse(enrollment.telephone(self.store, self.token)["linked"])

    async def test_gateway(self):
        self.enroll()
        enrollment.telephone(self.store, self.token, True)
        call = gateway.incoming(self.store, dict(radio_routes=ROUTES), trusted_number=ID)
        self.assertEqual(dial(call, self.code+"119#"), "connecting")
        busy = asyncio.Lock()

        async def serve(**kwargs):
            self.assertTrue(busy.locked())
            self.assertEqual(await kwargs["credentials"](), ["test", "password"])
            await kwargs["handler"](Mock(group=9))

        async def media(call, radio):
            self.assertEqual(call.phase, "receiving")
            dial(call, "*3")

        self.assertEqual(await gateway.connect(call, self.store, busy, serve, media), "network")
        self.assertFalse(busy.locked())
        async with busy:
            dial(call, "19#")
            self.assertEqual(await gateway.connect(call, self.store, busy, AsyncMock(), media), "STATION_BUSY")


class NetworkCalls(unittest.IsolatedAsyncioTestCase):
    async def test_static_menu(self):
        from voip.routes import demo_routes, KEYS, PROVIDERS, MORE
        for key, name in KEYS.items():
            call = Call(self.verify_demo, demo_routes(all_providers=True), trusted_number=ID)
            self.assertEqual(dial(call, "1234561#"), "network_help")
            self.assertEqual(call.digit(key), "provider" if name == "dmr" else "destination")
            self.assertEqual(call.network, name)
        for prefix, choices in (("", PROVIDERS), ("0", MORE)):
            for key, provider in choices.items():
                call = Call(self.verify_demo, demo_routes(all_providers=True), trusted_number=ID)
                self.assertEqual(dial(call, "12345611"+prefix+"#"),
                                 "more_help" if prefix else "provider_help")
                self.assertEqual(dial(call, key+"9#"), "connecting")
                self.assertEqual(call.provider, provider)
                if provider != "brandmeister":
                    serve = AsyncMock()
                    self.assertEqual(await gateway.connect(call, None, asyncio.Lock(), serve, None), "unsupported")
                    serve.assert_not_called()
        call = Call(self.verify_demo, ROUTES, trusted_number=ID)
        self.assertEqual(dial(call, "12345611"), "destination")
        self.assertEqual(call.provider, "brandmeister")
        self.assertEqual(dial(call, "03#"), "connecting")
        self.assertEqual(call.group, 3)

    @staticmethod
    def verify_demo(*args):
        return b"demo"

    async def test_dispatch(self):
        from voip.routes import KEYS, aliases
        names = aliases({"m17": {"42": "M17-TEST A"}, "iax direct": {"42": "Home"}})
        for key, network in KEYS.items():
            with self.subTest(network=network):
                routes = ROUTES + [dict(network=network, ptt=True)]
                call = Call(lambda *_: b"ok", routes, trusted_number=ID, destinations=names)
                self.assertEqual(dial(call, "1234561"+key+"42#"), "connecting")
                expected = names.get(network, {}).get("42", "42")
                async def serve(**kw):
                    if network == "dmr":
                        self.assertEqual(kw["group"], 42)
                    else:
                        self.assertEqual((kw["network"], kw["destination"]), (network, expected))
                    await kw["handler"](Mock(group=call.group, route=Mock(network=network)))

                async def media(call, channel):
                    self.assertEqual(dial(call, "*3"), "disconnecting")

                self.assertEqual(await gateway.connect(call, None, asyncio.Lock(), serve, media), "network")

    def test_denied(self):
        from voip.routes import aliases
        for entries in ({"unknown": {}}, {"m17": {"*": "x"}}, {"ysf": {"7": "bad\nname"}}):
            with self.assertRaises(ValueError):
                aliases(entries)
        call = Call(lambda *_: b"ok", [dict(network="ysf", ptt=False)], trusted_number=ID)
        self.assertEqual(dial(call, "12345614"), "unsupported")

    async def test_setup_prompt(self):
        from voip.prompts import phrase
        call = Call(lambda *_: b"ok", [dict(network="ysf", ptt=True)], trusted_number=ID)
        self.assertEqual(dial(call, "1234561412#"), "connecting")
        event = await gateway.connect(call, None, asyncio.Lock(),
                                      AsyncMock(return_value="NETWORK_SETUP_REQUIRED"), AsyncMock())
        self.assertIn("web", phrase(event, "en"))
        self.assertEqual(call.phase, "closed")

    async def test_switch_without_release(self):
        routes = ROUTES + [dict(network="echolink", ptt=True)]
        call = Call(lambda *_: b"ok", routes, trusted_number=ID)
        dial(call, "123456119#")
        busy = asyncio.Lock()

        async def menu(call):
            self.assertTrue(busy.locked())
            self.assertEqual(call.phase, "network")
            self.assertEqual(dial(call, "2123#"), "connecting")

        async def media(call, channel):
            if call.network == "dmr":
                self.assertEqual(dial(call, "*3"), "disconnecting")
            else:
                call.close()

        async def serve(**kw):
            await kw["handler"](Mock(group=9, route=Mock(network="dmr")))
            self.assertEqual(await kw["next_route"]("dmr"), ("echolink", "123"))
            await kw["handler"](Mock(group="123", route=Mock(network="echolink")))
            self.assertIsNone(await kw["next_route"]("echolink"))

        with patch("enrollment.phone_credentials", return_value=["test","password"]):
            self.assertEqual(await gateway.connect(call, None, busy, serve, media, menu=menu), "closed")
        self.assertFalse(busy.locked())
