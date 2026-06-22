"""Which computers may open the app: a list of addresses the admin keeps in Settings.

An empty list lets every computer in. The computer that runs the app is always let in,
so a wrong list can be put right from there.
"""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from i18n import tr

KEY = "allowed_addresses"


def parse(text: str) -> list[str]:
    """Addresses and ranges from text, one per line or separated by commas or spaces.

    Each is a single address (192.168.1.20) or a range (192.168.1.0/24). Returns them
    in a tidy form without repeats; raises ValueError naming the first one that is wrong.
    """
    rules: list[str] = []
    for item in re.split(r"[\s,;]+", str(text or "").strip()):
        if not item:
            continue
        try:
            rule = str(ipaddress.ip_network(item, strict=False))
        except ValueError:
            raise ValueError(
                tr(
                    "{0!r} is not an address (like 192.168.1.20) or a range (like 192.168.1.0/24)",
                    item,
                )
            ) from None
        if rule not in rules:
            rules.append(rule)
    return rules


def show(rule: str) -> str:
    """A rule as people write it: a single address without its /32 or /128."""
    network = ipaddress.ip_network(rule)
    return str(network.network_address) if network.num_addresses == 1 else rule


def _address(ip: str):
    address = ipaddress.ip_address(ip.split("%")[0])
    # A browser reaching an IPv4 address through an IPv6 socket shows up as ::ffff:a.b.c.d.
    return getattr(address, "ipv4_mapped", None) or address


def tidy(ip: str | None) -> str | None:
    """An address as people write it: 192.168.1.20, not ::ffff:192.168.1.20."""
    try:
        return str(_address(ip)) if ip else None
    except ValueError:
        return ip


def matches(ip: str | None, rules: list[str]) -> bool:
    """Whether `ip` is one of the addresses in `rules`. Nothing is let in by default."""
    try:
        address = _address(ip) if ip else None
    except ValueError:
        return False
    if address is None:
        return False
    for rule in rules:
        network = ipaddress.ip_network(rule)
        if address.version == network.version and address in network:
            return True
    return False


def is_allowed(ip: str | None, rules: list[str]) -> bool:
    """Whether a computer at `ip` may open the app. `ip` is None on the computer running it."""
    if ip is None or not rules:
        return True
    try:
        if _address(ip).is_loopback:
            return True
    except ValueError:
        return False
    return matches(ip, rules)


def get_allowed(path: Path | str | None = None) -> list[str]:
    import db  # db uses parse() for a user's own address, so it cannot be imported above

    with db.connect(path) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (KEY,)).fetchone()
    return row[0].split() if row else []


def set_allowed(text: str, path: Path | str | None = None, own_ip: str | None = None) -> list[str]:
    """Save the list. Refuses a list that would shut out `own_ip`, the admin saving it."""
    rules = parse(text)
    if not is_allowed(own_ip, rules):
        raise ValueError(
            tr(
                "This list does not include the computer you are on ({0}). Add it, or you would "
                "be shut out as soon as you save.",
                own_ip,
            )
        )
    import db

    with db.connect(path) as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (KEY, "\n".join(rules)),
        )
    return rules
