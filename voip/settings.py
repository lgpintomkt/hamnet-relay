"""Private incoming SIP account settings. No credentials in the public registry."""
import ipaddress
import re
import tomllib
from pathlib import Path


def settings(path):
    with open(path, "rb") as file:
        data = tomllib.load(file)
    cfg = data.get("voip", {})
    if cfg.get("enabled") is not True:
        return None
    if data["authorization"].get("remember_browser") is not True:
        raise ValueError("Telephone access needs remembered browser approvals")
    if "password" in cfg:
        raise ValueError("Use the dedicated SIP password_file")
    for field, pattern in (("number", r"[0-9]{2,32}"), ("username", r"[a-zA-Z0-9_.+-]{1,96}"),
                           ("registrar", r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}")):
        if not isinstance(cfg.get(field), str) or not re.fullmatch(pattern, cfg[field]):
            raise ValueError(f"Check voip.{field}")
    for field, default in (("port", 5060), ("local_port", 5062), ("rtp_port", 40000)):
        port = cfg.setdefault(field, default)
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError(f"Check voip.{field}")
    if (cfg["local_port"] < 1024 or not 1024 <= cfg["rtp_port"] <= 65534
            or cfg["rtp_port"] % 2 or cfg["local_port"] in (cfg["rtp_port"], cfg["rtp_port"]+1)):
        raise ValueError("Choose distinct unprivileged ports and an even RTP port")
    bind = ipaddress.IPv4Address(cfg["bind"])
    if bind.is_unspecified or bind.is_multicast:
        raise ValueError("Bind to the local station interface")
    if "proxy_port" in cfg:
        if (str(bind) != "127.0.0.1" or type(cfg["proxy_port"]) is not int
                or not 1024 <= cfg["proxy_port"] <= 65535
                or cfg["proxy_port"] in (cfg["local_port"], cfg["rtp_port"], cfg["rtp_port"]+1)):
            raise ValueError("Set distinct loopback ports for the WireProxy gateway")
    if cfg.setdefault("language", "en") not in ("en", "pt"):
        raise ValueError("Choose en or pt")
    if type(cfg.setdefault("trust_caller_id", True)) is not bool:
        raise ValueError("Check trust_caller_id")
    password = Path(cfg["password_file"])
    if not password.is_absolute() or not str(password).isprintable():
        raise ValueError("Supply the absolute host path to the SIP password file")
    return cfg
