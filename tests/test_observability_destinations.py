"""Destination classification: what counts as a local address (ADR-017)."""

import ipaddress
import socket
from types import SimpleNamespace

import pytest

from open_notebook.observability import destinations
from open_notebook.observability.destinations import (
    IN_PROCESS_HOST,
    UNKNOWN_HOST,
    classify_host,
    classify_host_blocking,
    classify_host_without_dns,
    destination_for_model,
    destination_for_url,
    host_from_url,
    is_local_ip,
)


@pytest.fixture(autouse=True)
def _clean_cache():
    destinations.clear_classification_cache()
    yield
    destinations.clear_classification_cache()


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "127.8.9.10",
        "::1",
        "10.1.2.3",
        "172.16.0.1",
        "172.31.255.254",
        "192.168.1.50",
        "100.64.0.1",  # CGNAT / Tailscale
        "fd12:3456::1",  # IPv6 unique local
        "0.0.0.0",
        "::ffff:192.168.1.5",  # IPv4-mapped private
    ],
)
def test_local_addresses(address):
    assert is_local_ip(ipaddress.ip_address(address)) is True


@pytest.mark.parametrize(
    "address",
    [
        "8.8.8.8",
        "1.1.1.1",
        "172.32.0.1",  # just outside 172.16/12
        "192.169.0.1",
        "100.128.0.1",  # just outside CGNAT
        "2606:4700::1111",
        "169.254.169.254",  # link-local: cloud metadata
        "fe80::1",
        "::ffff:8.8.8.8",
        "::ffff:169.254.169.254",
    ],
)
def test_non_local_addresses(address):
    assert is_local_ip(ipaddress.ip_address(address)) is False


def test_literal_hosts_need_no_dns(monkeypatch):
    def _no_dns(*args, **kwargs):
        raise AssertionError("DNS must not be consulted")

    monkeypatch.setattr(socket, "getaddrinfo", _no_dns)
    assert classify_host_without_dns("localhost") is True
    assert classify_host_without_dns("api.localhost") is True
    assert classify_host_without_dns("LOCALHOST.") is True
    assert classify_host_without_dns("127.0.0.1") is True
    assert classify_host_without_dns("[::1]") is True
    assert classify_host_without_dns("8.8.8.8") is False
    assert classify_host_without_dns(IN_PROCESS_HOST) is True
    assert classify_host_without_dns(UNKNOWN_HOST) is False
    assert classify_host_without_dns("") is False
    # A name needs a lookup.
    assert classify_host_without_dns("api.openai.com") is None


def _fake_dns(mapping):
    def getaddrinfo(host, *args, **kwargs):
        if host not in mapping:
            raise socket.gaierror("unknown host")
        return [(socket.AF_INET, 0, 0, "", (ip, 0)) for ip in mapping[host]]

    return getaddrinfo


def test_hostname_resolving_to_private_address_is_local(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns({"ollama": ["172.18.0.5"]}))
    assert classify_host_blocking("ollama") is True


def test_hostname_resolving_to_public_address_is_external(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", _fake_dns({"api.openai.com": ["104.18.6.192"]})
    )
    assert classify_host_blocking("api.openai.com") is False


def test_hostname_with_any_public_address_is_external(monkeypatch):
    """Split-horizon / rebinding: one public address is enough to refuse."""
    monkeypatch.setattr(
        socket, "getaddrinfo", _fake_dns({"mixed": ["10.0.0.5", "8.8.8.8"]})
    )
    assert classify_host_blocking("mixed") is False


def test_unresolvable_hostname_is_external(monkeypatch):
    """Fail closed: a name we cannot resolve is not known to be local."""
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns({}))
    assert classify_host_blocking("does-not-exist.invalid") is False


def test_classification_is_cached(monkeypatch):
    calls = []

    def getaddrinfo(host, *args, **kwargs):
        calls.append(host)
        return [(socket.AF_INET, 0, 0, "", ("10.0.0.9", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    assert classify_host_blocking("nas") is True
    assert classify_host_blocking("nas") is True
    assert destinations.cached_classification("nas") is True
    assert calls == ["nas"]


@pytest.mark.asyncio
async def test_async_classification_matches(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns({"lmstudio": ["192.168.1.9"]}))
    assert await classify_host("lmstudio") is True
    assert await classify_host("127.0.0.1") is True


def test_allowlisted_hosts_are_local(monkeypatch):
    monkeypatch.setenv(
        destinations.ALLOWED_HOSTS_ENV, "llm.corp.example, .internal.example"
    )
    assert classify_host_without_dns("llm.corp.example") is True
    assert classify_host_without_dns("gpu1.internal.example") is True
    assert classify_host_without_dns("internal.example") is True
    assert classify_host_without_dns("evil-internal.example") is None
    assert classify_host_without_dns("corp.example") is None


def test_host_from_url():
    assert host_from_url("http://Localhost:11434/v1") == "localhost"
    assert host_from_url("https://api.openai.com/v1") == "api.openai.com"
    assert host_from_url("http://[::1]:8080/") == "::1"
    assert host_from_url("ollama:11434") == "ollama"
    assert host_from_url("") is None
    assert host_from_url(None) is None


def test_destination_for_url():
    local = destination_for_url("http://127.0.0.1:11434")
    assert (local.host, local.is_local) == ("127.0.0.1", True)
    named = destination_for_url("https://api.openai.com/v1")
    # A name is not classified until it is resolved.
    assert (named.host, named.is_local) == ("api.openai.com", None)
    missing = destination_for_url(None)
    assert (missing.host, missing.is_local) == (UNKNOWN_HOST, False)


def test_destination_for_model_reads_the_resolved_endpoint():
    ollama = SimpleNamespace(provider="ollama", base_url="http://localhost:11434")
    assert destination_for_model(ollama).is_local is True

    azure = SimpleNamespace(
        provider="azure", base_url=None, azure_endpoint="https://x.openai.azure.com"
    )
    assert destination_for_model(azure).host == "x.openai.azure.com"

    in_process = SimpleNamespace(provider="transformers")
    assert destination_for_model(in_process).host == IN_PROCESS_HOST
    assert destination_for_model(in_process).is_local is True


def test_model_without_an_endpoint_is_not_local():
    """Fail closed: no readable endpoint means unknown, never local."""
    opaque = SimpleNamespace(provider="mystery")
    destination = destination_for_model(opaque)
    assert destination.host == UNKNOWN_HOST
    assert destination.is_local is False
