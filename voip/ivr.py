"""One call, serialized by the gateway. Only the transport may assert a PBX identity."""
from time import monotonic

from headless import Problem
from voip.identity import decode
from voip.routes import KEYS, PROVIDERS, MORE


class Call:
    def __init__(self, verify, routes, *, trusted_number=None, clock=monotonic, destinations=None):
        self.verify = verify
        self.clock = clock
        self.routes = routes
        self.network = None
        self.provider = None
        self.destinations = destinations or {}
        self.identifier = None
        if trusted_number is not None:
            try:
                decode(trusted_number)
                self.identifier = trusted_number
            except ValueError:
                pass
        self.revision = None
        self.group = None
        self.buffer = ""
        self.failures = 0
        self.private = None
        self.armed_until = 0
        self.phase = "code" if self.identifier else "identify"
        self.deadline = clock() + 45
        self.session_end = clock() + 1800

    def _enter(self, phase, seconds=45):
        self.phase = phase
        self.buffer = ""
        self.deadline = self.clock() + seconds
        return phase

    def close(self):
        self.revision = None
        self.identifier = None
        self.group = None
        return self._enter("closed")

    def tick(self):
        """Poll even without DTMF. Closing the call always closes its PTT socket."""
        if self.phase == "closed":
            return None
        now = self.clock()
        if now >= self.session_end:
            return self.close()
        if self.phase == "receiving" and self.armed_until and now >= self.armed_until:
            self.armed_until = 0
            return self._enter("releasing", 3)
        if now >= self.deadline:
            if self.phase in ("transmitting", "pressing", "preparing_ptt"):
                return self._enter("releasing", 3)
            if self.phase == "receiving":
                self.buffer = ""
                self.deadline = self.session_end
            else:
                return self.close()
        return None

    def connected(self, group):
        if self.phase != "connecting" or group != self.group or self.tick():
            return self.close()
        return self._enter("receiving", 1800)

    def pressed(self):
        if self.phase != "pressing" or self.tick():
            return self.close()
        return self._enter("transmitting", 29)

    def released(self):
        if self.phase != "releasing" or self.tick():
            return self.close()
        return self._enter("receiving", 1800)

    def _failure(self):
        self.failures += 1
        self.buffer = ""
        if self.failures >= 3:
            return self.close()
        return "retry"

    def prepared(self, group):
        """Called only for a verified Headless ready response on this gesture."""
        if self.phase != "preparing_ptt" or group != self.group or self.tick():
            return self.close()
        self.armed_until = self.clock() + 4
        self._enter("receiving", 1800)
        self.buffer = "*9"
        return "ready_ptt"

    def digit(self, key):
        """One normalized digit. No buffering of presses across radio preflight."""
        if self.phase == "closed":
            return None
        if expired := self.tick():
            return expired
        if len(key) != 1 or key not in "0123456789*#":
            return None
        if self.phase in ("identify", "code", "destination"):
            if key == "*":
                self.buffer = ""
                return self.phase
            if key != "#":
                self.buffer += key
                if len(self.buffer) > (8 if self.phase == "destination" else 32):
                    return self.close()
                if self.phase != "code" or len(self.buffer) != 6:
                    return None
            value, self.buffer = self.buffer, ""
            if self.phase == "identify":
                try:
                    decode(value)
                except ValueError:
                    return self._failure()
                self.identifier = value
                return self._enter("code")
            if self.phase == "code":
                if len(value) != 6:
                    return self._failure()
                try:
                    self.revision = self.verify(self.identifier, value)
                except Problem:
                    return self._failure()
                if not self.revision:
                    return self._failure()
                return self._enter("consent")
            limit = {"dmr": 16777215, "p25": 65535, "nxdn": 65535}.get(self.network, 99999999)
            shortcut = self.destinations.get(self.network, {}).get(value)
            if not shortcut and (not value or not 1 <= int(value) <= limit):
                return "invalid_group"
            self.group = int(value) if self.network == "dmr" else (shortcut or value)
            return self._enter("connecting", 240)
        if self.phase == "consent":
            if key not in ("1", "2"):
                return self.close()
            self.private = key == "1"
            return self._enter("network")
        if self.phase == "network":
            if key == "#":
                self._enter("network")
                return "network_help"
            name = KEYS.get(key)
            if name and any(r.get("network") == name and r.get("ptt") is True
                            for r in self.routes):
                self.network = name
                self.provider = None
                if name == "dmr":
                    providers = {r.get("provider") for r in self.routes
                                 if r.get("network") == "dmr" and r.get("ptt") is True
                                 and r.get("destination") == "visible_group"}
                    if providers != {"brandmeister"}:
                        return self._enter("provider") if providers else "unsupported"
                    self.provider = "brandmeister"
                return self._enter("destination")
            return "unsupported"
        if self.phase in ("provider", "more"):
            first = self.phase == "provider"
            if key == "*":
                return self._enter("network" if first else "provider")
            if key == "#":
                self._enter(self.phase)
                return self.phase + "_help"
            if first and key == "0":
                return self._enter("more")
            choice = (PROVIDERS if first else MORE).get(key)
            if choice and any(r.get("network") == "dmr" and r.get("provider") == choice
                              and r.get("ptt") is True and r.get("destination") == "visible_group"
                              for r in self.routes):
                self.provider = choice
                return self._enter("destination")
            return "unsupported"
        if self.phase in ("transmitting", "pressing", "preparing_ptt"):
            return self._enter("releasing", 3) if key == "#" else None
        if self.phase != "receiving":
            return None
        if key == "#":
            if self.armed_until:
                self.armed_until = 0
                return self._enter("releasing", 3)
            self.buffer = ""
            return None
        if self.armed_until and key != "9":
            self.armed_until = 0
            return self._enter("releasing", 3)
        self.buffer += key
        if self.buffer == "*9" and not self.armed_until:
            return self._enter("preparing_ptt", 45)
        if self.buffer in ("*", "*9"):
            self.deadline = self.clock() + 3
            return None
        command, self.buffer = self.buffer, ""
        self.deadline = self.session_end
        if command == "*99":
            # A slow preflight must never cause delayed TX. Ask again once ready.
            if self.clock() < self.armed_until:
                self.armed_until = 0
                return self._enter("pressing", 3)
            return None
        if command == "*3":
            self.group = None
            self.armed_until = 0
            return self._enter("disconnecting", 60)
        return {"*0": "status", "*1": "help"}.get(command)

    def disconnected(self):
        if self.phase != "disconnecting" or self.tick():
            return self.close()
        return self._enter("network")
