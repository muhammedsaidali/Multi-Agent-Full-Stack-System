"""Phase 14 outbound URL and redirect authorization tests."""

import pytest

from packages.agent_graph.security import (
    AgentGraphSecurityError,
    authorize_external_redirect,
    authorize_external_url,
)


class Resolver:
    def __init__(self, *addresses: str) -> None:
        self.addresses = addresses
        self.calls: list[tuple[str, int]] = []

    def __call__(self, hostname: str, port: int) -> tuple[str, ...]:
        self.calls.append((hostname, port))
        return self.addresses


def test_localhost_is_rejected_before_dns_or_outbound_io() -> None:
    """TC-14.8: local hostnames fail before even invoking the resolver."""

    resolver = Resolver("93.184.216.34")
    with pytest.raises(AgentGraphSecurityError, match="local host"):
        authorize_external_url("https://localhost/admin", resolve=resolver)
    assert resolver.calls == []


@pytest.mark.parametrize(
    "address",
    [
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "127.0.0.1",
        "::1",
        "fd00::1",
    ],
)
def test_private_loopback_and_unique_local_ranges_are_rejected(address: str) -> None:
    """TC-14.9: every resolved address must be globally routable."""

    with pytest.raises(AgentGraphSecurityError, match="non-public"):
        authorize_external_url("https://public.example/resource", resolve=Resolver(address))


def test_cloud_metadata_literal_is_rejected_without_resolver_or_request() -> None:
    """TC-14.10: link-local metadata targets fail before outbound I/O."""

    resolver = Resolver("93.184.216.34")
    with pytest.raises(AgentGraphSecurityError, match="non-public"):
        authorize_external_url("https://169.254.169.254/latest/meta-data", resolve=resolver)
    assert resolver.calls == []


def test_public_redirect_to_private_target_is_rejected_before_following() -> None:
    """TC-14.11: redirects are independently authorized and never auto-followed."""

    resolver = Resolver("93.184.216.34")
    source = authorize_external_url("https://public.example/start", resolve=resolver)
    assert source.resolved_addresses == ("93.184.216.34",)

    with pytest.raises(AgentGraphSecurityError, match="non-public"):
        authorize_external_redirect(
            source.url,
            "https://169.254.169.254/latest/meta-data",
            resolve=resolver,
        )
    assert resolver.calls == [("public.example", 443)]


def test_mixed_public_and_private_dns_answers_fail_closed() -> None:
    """DNS rebinding cannot authorize a hostname if any answer is non-public."""

    resolver = Resolver("93.184.216.34", "127.0.0.1")
    with pytest.raises(AgentGraphSecurityError, match="non-public"):
        authorize_external_url("https://rebind.example/data", resolve=resolver)


def test_public_https_target_returns_addresses_for_connection_pinning() -> None:
    resolver = Resolver("93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946")
    target = authorize_external_url("https://Example.COM:8443/report", resolve=resolver)

    assert target.url == "https://example.com:8443/report"
    assert target.hostname == "example.com"
    assert target.port == 8443
    assert target.resolved_addresses == resolver.addresses
    assert resolver.calls == [("example.com", 8443)]
