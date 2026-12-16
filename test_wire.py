import asyncio
import unittest
from unittest.mock import patch
import station


class Bridge(unittest.IsolatedAsyncioTestCase):
    async def test_adb_tap(self):
        calls = []

        async def socket(r, w):
            for _ in range(2):
                size = int(await r.readexactly(4), 16)
                calls.append((await r.readexactly(size)).decode())
                w.write(b"OKAY")
            w.write(
                b"Physical size: 720x1348\r\n"
                if calls[-1] == "shell:wm size"
                else b"RELAY_INPUT_OK\r\n"
            )
            await w.drain()
            w.close()

        server = await asyncio.start_server(socket, "127.0.0.1", 0)
        dial = asyncio.open_connection
        async with server:
            with patch.object(
                asyncio,
                "open_connection",
                new=lambda h, p: dial(h, server.sockets[0].getsockname()[1]),
            ):
                self.assertTrue(
                    await station.GuestTouch().perform(
                        dict(action="tap", u=32768, v=32768)
                    )
                )
                self.assertTrue(await station.navigate("DOWN"))
            self.assertEqual(calls[::2], ["host:transport:127.0.0.1:6520"] * 3)
            self.assertEqual(
                calls[3], "shell:input touchscreen tap 360 674 && echo RELAY_INPUT_OK"
            )
            self.assertEqual(
                calls[5],
                "shell:input dpad keyevent KEYCODE_DPAD_DOWN && echo RELAY_INPUT_OK",
            )
