"""Private Relay-side call runner. The SIP edge must never receive the vault or station token."""
import asyncio
from functools import partial

import enrollment
from headless import Problem
from voip.ivr import Call


def incoming(registry, capabilities, *, trusted_number=None):
    if not registry.voip_number or not registry.remember:
        raise Problem("Telephone access disabled")
    return Call(partial(enrollment.authorize_phone, registry),
                capabilities.get("radio_routes", ()), trusted_number=trusted_number)


async def connect(call, registry, busy, serve, media):
    """serve is the server-side serve_dmr binding with URL and token already bound.

    The caller must cancel this coroutine on SIP loss, even during startup.
    media bridges the verified DMRCall and returns after *3 or hangup.
    """
    if call.phase != "connecting" or not call.revision or type(call.private) is not bool:
        raise Problem("Telephone session unavailable")
    if busy.locked():
        call.close()
        return "STATION_BUSY"

    async def credentials():
        if call.phase != "connecting" or call.tick():
            raise Problem("Call expired")
        return enrollment.phone_credentials(registry, call.identifier, call.revision)

    async def handler(radio):
        if call.connected(radio.group) != "receiving":
            raise Problem("Unexpected destination")
        await media(call, radio)

    try:
        async with busy, asyncio.timeout_at(asyncio.get_running_loop().time() +
                                           call.session_end - call.clock()):
            await serve(group=call.group, licensed=True, private=call.private,
                        credentials=credentials, handler=handler)
        if call.phase == "disconnecting":
            return call.disconnected()
        return call.close()
    except BaseException:
        call.close()
        raise
