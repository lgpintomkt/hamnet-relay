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
                capabilities.get("radio_routes", ()), trusted_number=trusted_number,
                destinations=registry.voip_destinations)


async def connect(call, registry, busy, serve, media, *, menu=None):
    """Bind serve_dmr for DMR and serve_network for other routes with bind_sdk.

    Supply menu(call) to collect the next route after *3 in the same lease.
    The caller must cancel this coroutine on SIP loss, even during startup.
    media bridges the verified call and returns after *3 or hangup.
    """
    if call.phase != "connecting" or not call.revision or type(call.private) is not bool:
        raise Problem("Telephone session unavailable")
    # The current SDK only accepts a group number for DMR.
    def supported():
        return call.network != "dmr" or call.provider == "brandmeister"

    if not supported():
        call.close()
        return "unsupported"
    if busy.locked():
        call.close()
        return "STATION_BUSY"

    async def credentials():
        if call.phase != "connecting" or call.tick():
            raise Problem("Call expired")
        return enrollment.phone_credentials(registry, call.identifier, call.revision)

    async def handler(radio):
        if (menu or call.network != "dmr") and radio.route.network != call.network:
            raise Problem("Unexpected network")
        if call.connected(radio.group) != "receiving":
            raise Problem("Unexpected destination")
        await media(call, radio)

    async def next_route(current):
        if current != call.network or call.phase != "disconnecting":
            return None
        if call.disconnected() != "network":
            return None
        await menu(call)
        if call.phase != "connecting" or call.tick() or not call.revision:
            return None
        if not supported():
            call.close()
            return None
        # Recheck that the linked enrollment remains valid without logging in again.
        await credentials()
        return call.network, str(call.group)

    try:
        async with busy, asyncio.timeout_at(asyncio.get_running_loop().time() +
                                           call.session_end - call.clock()):
            target = (dict(group=call.group) if call.network == "dmr"
                      else dict(network=call.network, destination=call.group))
            if menu:
                target = dict(network=call.network, destination=str(call.group),
                              next_route=next_route, via_dmr=True)
            outcome = await serve(**target, licensed=True, private=call.private,
                                  credentials=credentials, handler=handler)
        if isinstance(outcome, str):
            call.close()
            return outcome
        if call.phase == "disconnecting":
            return call.disconnected()
        return call.close()
    except BaseException:
        call.close()
        raise


def bind_sdk(base, token):
    from qso_headless import RadioFailure, serve_dmr, serve_network

    async def serve(**options):
        runner = serve_dmr if "group" in options else serve_network
        try:
            return await runner(base, token, **options)
        except Exception as error:
            while isinstance(error, BaseExceptionGroup):
                error = error.exceptions[0]
            if isinstance(error, RadioFailure):
                return error.code
            raise
    return serve
