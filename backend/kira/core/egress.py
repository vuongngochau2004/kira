"""Which configured service hosts lie outside the deployment.

In production every core service URL must point to a private address, a container
or host name without a domain, an ``.internal`` / ``.local`` / ``.lan`` name, or a host the operator lists
explicitly (a self-hosted server reachable under a public domain). Public plugins require an exact opt-in.
"""

import ipaddress
import urllib.parse

_INTERNAL_SUFFIXES = (".internal", ".local", ".lan", ".localhost")


def host_of(value: str) -> str:
    """Host of a URL (``http://tei:80``) or of a bare ``host[:port]``."""
    target = value if "://" in value else f"//{value}"
    return (urllib.parse.urlsplit(target).hostname or "").lower()


def _listed(host: str, allowed: set[str]) -> bool:
    # "example.vn" allows that host only; ".example.vn" allows its subdomains.
    return host in allowed or any(
        entry.startswith(".") and host.endswith(entry) for entry in allowed
    )


def is_internal(host: str, allowed: set[str]) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host or host.endswith(_INTERNAL_SUFFIXES) or _listed(host, allowed)
    return address.is_private or address.is_loopback or address.is_link_local


def external_services(services: dict[str, str], allowed: set[str]) -> list[str]:
    """``"NAME (host)"`` for every configured service whose host is not internal; empty values are skipped."""
    allowed = {entry.strip().lower() for entry in allowed if entry.strip()}
    return [
        f"{name} ({host_of(value)})"
        for name, value in services.items()
        if value.strip() and not is_internal(host_of(value), allowed)
    ]


def require_plugin_host(plugin: str, url: str, app_env: str, allowed_hosts: str) -> None:
    """Public plugins in production require their exact hostname in the deployment allowlist."""
    host = host_of(url)
    if app_env == "production" and host not in {
        item.strip().lower() for item in allowed_hosts.split(",")
    }:
        raise ValueError(f"Enable {plugin} egress by listing {host} in EGRESS_ALLOWED_HOSTS")
