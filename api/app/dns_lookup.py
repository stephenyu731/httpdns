import ipaddress
import re
from dataclasses import dataclass

import dns.edns
import dns.exception
import dns.flags
import dns.message
import dns.query
import dns.rcode
import dns.rdatatype

from . import config

_LABEL_RE = re.compile(r"^[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?$")


@dataclass
class LookupResult:
    rcode: str
    ttl: int
    records: list[dict]
    ips: list[str]


def normalize_host(host: str) -> str:
    value = host.strip().rstrip(".").lower()
    if not value or len(value) > 253:
        raise ValueError("invalid host")

    try:
        if not value.isascii():
            value = value.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("invalid host") from exc

    if len(value) > 253:
        raise ValueError("invalid host")

    try:
        ipaddress.ip_address(value)
    except ValueError:
        pass
    else:
        raise ValueError("IP literal not allowed")

    if any(not _LABEL_RE.match(label) for label in value.split(".")):
        raise ValueError("invalid host")
    return value


def normalize_client_ip(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError as exc:
        raise ValueError("invalid client_ip") from exc


def normalize_dns_server(value: str | None) -> str | None:
    if not value:
        return None
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError as exc:
        raise ValueError("invalid dns server") from exc

    if not config.ALLOW_PRIVATE_DNS:
        check = address.ipv4_mapped if isinstance(address, ipaddress.IPv6Address) else None
        if check is None:
            check = address
        if (
            not check.is_global
            or check.is_private
            or check.is_loopback
            or check.is_link_local
            or check.is_multicast
            or check.is_reserved
            or check.is_unspecified
        ):
            raise ValueError("dns server not allowed")

    return str(address)


def _make_query(qname: str, rdtype: str, client_ip: str | None):
    options = []
    if client_ip:
        # IPv4 預設 /24，IPv6 預設 /56
        options.append(dns.edns.ECSOption(client_ip))
    return dns.message.make_query(qname, rdtype, use_edns=0, options=options)


def lookup(
    qname: str,
    rdtype: str,
    client_ip: str | None,
    dns_server: str | None = None,
) -> LookupResult:
    query = _make_query(qname, rdtype, client_ip)
    if dns_server:
        target_host = dns_server
        target_port = 53
    else:
        target_host = config.UNBOUND_HOST
        target_port = config.UNBOUND_PORT

    try:
        response = dns.query.udp(
            query,
            target_host,
            port=target_port,
            timeout=config.DNS_TIMEOUT,
        )
        if response.flags & dns.flags.TC:
            response = dns.query.tcp(
                query,
                target_host,
                port=target_port,
                timeout=config.DNS_TIMEOUT,
            )
    except dns.exception.Timeout as exc:
        raise TimeoutError("dns query timed out") from exc
    except (dns.exception.DNSException, OSError) as exc:
        raise RuntimeError(str(exc)) from exc

    records: list[dict] = []
    ips: list[str] = []
    ttls: list[int] = []

    for rrset in response.answer:
        rtype = dns.rdatatype.to_text(rrset.rdtype)
        for rdata in rrset:
            value = rdata.to_text()
            records.append(
                {
                    "name": rrset.name.to_text(omit_final_dot=True),
                    "type": rtype,
                    "ttl": rrset.ttl,
                    "data": value,
                }
            )
            ttls.append(rrset.ttl)
            if rdtype in ("A", "AAAA") and rtype == rdtype:
                ips.append(value)

    # NXDOMAIN/NODATA 沒有 answer：用 authority 的 SOA 推估 negative TTL
    if not ttls:
        for rrset in response.authority:
            if rrset.rdtype == dns.rdatatype.SOA and len(rrset) > 0:
                ttls.append(min(rrset.ttl, rrset[0].minimum))

    ttl = min(ttls) if ttls else config.TTL_MIN
    ttl = max(config.TTL_MIN, min(ttl, config.TTL_MAX))

    return LookupResult(
        rcode=dns.rcode.to_text(response.rcode()),
        ttl=ttl,
        records=records,
        ips=ips,
    )
