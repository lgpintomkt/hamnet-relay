"""Station-local keypad aliases. Keep phone input separate from Android labels."""
import re

KEYS = dict(zip("1234567890*", (
    "dmr", "echolink", "allstarlink", "ysf", "d-star", "m17", "p25", "nxdn",
    "iax direct", "beacon", "irlp"), strict=True))


PROVIDERS = dict(zip("123456789", (
    "brandmeister", "tgif", "hamthings", "system x", "amcomm", "vkdmr",
    "dmr+", "adn systems", "bc-trbo nextgen"), strict=True))
MORE = {"1": "dvsph network", "2": "custom server", "3": "freedmr"}


def demo_routes(*, all_providers=False):
    return ([dict(network=n, ptt=True) for n in KEYS.values() if n != "dmr"] +
            [dict(network="dmr", provider=p, destination="visible_group", ptt=True)
             for p in ((*PROVIDERS.values(), *MORE.values()) if all_providers else ("brandmeister",))])


def aliases(config):
    if not isinstance(config, dict):
        raise ValueError("Invalid VoIP destinations")
    for network, entries in config.items():
        if network not in KEYS.values() or network in ("dmr", "p25", "nxdn", "allstarlink", "irlp") or not isinstance(entries, dict):
            raise ValueError("Use direct digits for numeric networks")
        for key, name in entries.items():
            if (not re.fullmatch("[0-9]{1,8}", key) or not isinstance(name, str)
                    or not re.fullmatch(r"[A-Za-z0-9*][A-Za-z0-9* ._/-]{0,62}", name)
                    or name != " ".join(name.split()) or name.isdigit()):
                raise ValueError("Expected a numeric shortcut and a named destination")
    return config
