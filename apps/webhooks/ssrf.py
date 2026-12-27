"""SSRF protection validator for outbound webhook URLs.

Controls enforced (OWASP API7:2023):
- HTTPS-only in production (configurable only in local dev).
- Blocks loopback, private (RFC1918), link-local (including 169.254.169.254 cloud metadata),
  multicast, reserved, unspecified, and carrier-grade NAT (100.64.0.0/10) addresses.
- Validates both literal IP hosts and every resolved DNS address (IPv4 + IPv6).
- Rejects embedded userinfo credentials (e.g., https://user:pass@host).
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


class UnsafeWebhookURLError(ValueError):
    """Raised when a webhook destination fails SSRF safety checks."""


_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_BLOCKED_HOSTNAMES = frozenset({"localhost", "metadata.google.internal", "metadata.goog"})


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or (isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK)
    )


def validate_webhook_url(url: str, *, allow_http: bool = False) -> list[str]:
    """Validate `url` against SSRF rules and return verified resolved IP addresses."""
    parsed = urlparse(url.strip())
    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    if parsed.scheme.lower() not in allowed_schemes:
        raise UnsafeWebhookURLError(
            f"Webhook URL scheme must be {' or '.join(sorted(allowed_schemes))}."
        )
    if not parsed.hostname:
        raise UnsafeWebhookURLError("Webhook URL must include a valid hostname.")
    if parsed.username or parsed.password:
        raise UnsafeWebhookURLError("Webhook URL must not contain embedded credentials.")

    hostname = parsed.hostname.lower().rstrip(".")
    if (
        hostname in _BLOCKED_HOSTNAMES
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
    ):
        raise UnsafeWebhookURLError(f"Webhook hostname '{hostname}' is blocked.")

    # Direct IP literal check
    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_forbidden_ip(ip_literal):
            raise UnsafeWebhookURLError(f"Webhook IP '{ip_literal}' is in a restricted range.")
        return [str(ip_literal)]

    # DNS resolution check (all A and AAAA records must be public)
    try:
        addr_info = socket.getaddrinfo(
            hostname,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            proto=socket.IPPROTO_TCP,
        )
    except socket.gaierror as exc:
        raise UnsafeWebhookURLError(f"Could not resolve webhook host '{hostname}'.") from exc

    resolved_ips: list[str] = []
    for entry in addr_info:
        ip_str = str(entry[4][0])
        ip_obj = ipaddress.ip_address(ip_str)
        if _is_forbidden_ip(ip_obj):
            raise UnsafeWebhookURLError(
                f"Webhook host '{hostname}' resolved to restricted IP '{ip_str}'."
            )
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)

    if not resolved_ips:
        raise UnsafeWebhookURLError(f"Webhook host '{hostname}' resolved to no addresses.")
    return resolved_ips
