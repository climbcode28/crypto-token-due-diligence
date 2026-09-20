#!/usr/bin/env python3
"""Bounded market inputs, not a research/reporting or trading engine. Python 3.10+."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
import email.utils
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode, urlsplit
import uuid

VERSION = "1.1.0"
SCHEMA = "crypto-research-v1"
MIB = 1024 * 1024
MAX_RESPONSE = 2 * MIB
SOURCES = {"coinmarketcap": "pro-api.coinmarketcap.com", "coingecko": "api.coingecko.com",
           "kraken": "api.kraken.com", "coinbase": "api.exchange.coinbase.com"}
NATIVE_IDS = {"coinmarketcap:1": "BTC", "coinmarketcap:1027": "ETH", "coinmarketcap:5426": "SOL",
              "coingecko:bitcoin": "BTC", "coingecko:ethereum": "ETH", "coingecko:solana": "SOL"}


class Invalid(ValueError):
    """Invalid local input, or an invalid provider payload at the adapter boundary."""


def need(condition, message):
    if not condition:
        raise Invalid(message)


def integer(value, low=0, high=1_000_000):
    need(type(value) is int and low <= value <= high, "integer outside allowed range")
    return value


def number(value):
    need(type(value) in (str, int, Decimal), "quantity must be a decimal, not a Boolean/float")
    s = str(value)
    need(len(s) <= 128 and re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?", s),
         "invalid decimal quantity")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise Invalid("invalid decimal quantity") from None
    need(d.is_finite() and abs(d.adjusted()) <= 100, "quantity magnitude outside supported range")
    return d


def decimal_string(value):
    return format(number(value), "f")


def unique_object(pairs):
    result = {}
    for k, v in pairs:
        need(k not in result, "duplicate JSON key")
        result[k] = v
    return result


def decode(raw, limit=MAX_RESPONSE):
    need(len(raw) <= limit, "input exceeds byte limit")
    try:
        return json.loads(raw, object_pairs_hook=unique_object, parse_float=Decimal,
                          parse_constant=lambda _: (_ for _ in ()).throw(Invalid("nonfinite JSON")))
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise Invalid("invalid JSON") from None


def encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      indent=2, default=decimal_string).encode("utf-8") + b"\n"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def stamp(epoch=None):
    return datetime.fromtimestamp(time.time() if epoch is None else float(epoch), timezone.utc).isoformat().replace("+00:00", "Z")


def epoch(value):
    need(isinstance(value, str) and re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|[+-]\d\d:\d\d)", value), "timestamp must include timezone")
    try:
        # Preserve nanoseconds numerically instead of losing them through datetime's microseconds.
        base, fraction = re.sub(r"\.\d+(?=Z|[+-])", "", value), re.search(r"\.(\d+)", value)
        return Decimal(int(datetime.fromisoformat(base.replace("Z", "+00:00")).timestamp())) + (
            Decimal("0." + fraction[1]) if fraction else Decimal(0))
    except (ValueError, OverflowError):
        raise Invalid("invalid timestamp") from None


def normalized_time(value):
    if value is None:
        return None
    e = epoch(value)
    seconds = int(e // 1)
    fraction = e - seconds
    base = datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    return base + (format(fraction, "f")[1:].rstrip("0") if fraction else "") + "Z"


def freshness(observed_at, retrieved_at, as_of, ttl=900):
    if observed_at is None:
        return "unknown"
    observed, retrieved, assessed = epoch(observed_at), epoch(retrieved_at), epoch(as_of)
    if observed > retrieved + 300 or observed > assessed:
        return "unknown"
    return "fresh" if assessed - observed <= ttl else "stale"


def redact(value):
    """Redact known environment secrets and credential-shaped fields before any persistence."""
    secrets = [v for k, v in os.environ.items() if len(v) >= 4 and re.search(
        r"KEY|TOKEN|SECRET|PASSWORD|AUTH|COOKIE|(?:RPC_URL|DRPC_URL)$", k, re.I)]
    def credential_field(key):
        # Recognize prefixed/camel-case credential names, not words like "tokenomics".
        key = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", key)
        key = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key).lower()
        parts = re.findall(r"[a-z0-9]+", key)
        pairs = set(zip(parts, parts[1:]))
        return bool(set(parts) & {"secret", "password", "authorization", "cookie"}
                    or (parts and parts[-1] in {"token", "apikey", "drpckey", "clientsecret", "accesstoken", "refreshtoken"})
                    or pairs & {("api", "key"), ("drpc", "key"), ("private", "key")})
    def walk(v):
        if isinstance(v, dict):
            return {k: ("[REDACTED]" if credential_field(k)
                        else walk(x)) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, str):
            for secret in sorted(secrets, key=len, reverse=True):
                v = v.replace(secret, "[REDACTED]")
            v = re.sub(r"(?i)([?&](?:api[_-]?key|key|dkey|token|access_token|secret|password)=)[^&#\s]+", r"\1[REDACTED]", v)
            v = re.sub(r"(?i)(https?://)[^/\s@]+@", r"\1[REDACTED]@", v)
            v = re.sub(r"(?i)(?:Bearer\s+)[A-Za-z0-9._~+/=-]+", "Bearer [REDACTED]", v)
            v = re.sub(r'''(?ix)((?:["']?)(?:api[_-]?key|dkey|access_token|secret|password|authorization|cookie)(?:["']?)\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;&}\]]+)''', r'\1"[REDACTED]"', v)
        return v
    return walk(value)


def safe_path(root, relative):
    p = Path(relative)
    need(not p.is_absolute() and p.parts and all(x not in ("..", ".") for x in p.parts), "unsafe artifact path")
    base = Path(root).resolve()
    current = base
    for part in p.parts:
        current = current / part
        need(not current.is_symlink(), "symlink artifact is forbidden")
    need(current.resolve().is_relative_to(base), "artifact escapes run")
    return current


def atomic(root, name, value):
    path = safe_path(root, name)
    fd, temporary = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded(value)); handle.flush(); os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_file(path, limit=MAX_RESPONSE):
    with Path(path).open("rb") as handle:
        return decode(handle.read(limit + 1), limit)


def new_id(prefix):
    return prefix + "-" + uuid.uuid4().hex[:16]


def init_run(root, data, now=None):
    now = time.time() if now is None else now
    need(isinstance(data, dict), "intake must be an object")
    allowed = {"request", "requested_urls", "targets", "mode", "depth", "constraints", "received_at", "limits"}
    need(set(data) <= allowed, "unsupported intake fields")
    need(isinstance(data.get("request"), str) and data["request"].strip(), "original request required")
    mode, depth = data.get("mode", "single"), data.get("depth", "balanced")
    need(mode in ("single", "comparison", "discovery") and depth in ("balanced", "deep"), "invalid mode/depth")
    targets, urls, constraints = data.get("targets", []), data.get("requested_urls", []), data.get("constraints", {})
    need(isinstance(targets, list) and (mode == "discovery" or targets), "targets required")
    for target in targets:
        need(isinstance(target, dict) and isinstance(target.get("input"), str) and target["input"].strip(), "invalid target")
        need(set(target) <= {"input", "asset_hint", "chain_hint", "address_hint"}, "unsupported target field")
    need(isinstance(urls, list) and all(isinstance(u, dict) and set(u) == {"url", "purpose"}
         and all(isinstance(v, str) for v in u.values()) for u in urls), "invalid supplied URLs")
    need(isinstance(constraints, dict), "constraints must be an object")
    total = (1500 if mode == "single" else 2400) if depth == "deep" else (600 if mode == "single" else 1200)
    received = epoch(data["received_at"]) if "received_at" in data else Decimal(str(now))
    need(received <= Decimal(str(now)) + 5, "request arrival is in the future")
    deadline = received + total
    if constraints.get("user_deadline_at"):
        deadline = min(deadline, epoch(constraints["user_deadline_at"]))
    need(deadline >= received, "deadline precedes receipt")
    duration = deadline - received
    cutoff = deadline - min(duration, max(Decimal(120), duration / 5))
    limits = {"helper_attempts": (120 if mode == "single" else 240) if depth == "deep" else (60 if mode == "single" else 120),
              "host_tool_operations": (24 if mode == "single" else 60) if depth == "deep" else (12 if mode == "single" else 30),
              "body_bytes": (64 if depth == "deep" else 32) * MIB, "response_bytes": MAX_RESPONSE}
    overrides = data.get("limits", {})
    need(isinstance(overrides, dict) and set(overrides) <= set(limits), "unknown limit")
    for k, v in overrides.items():
        limits[k] = integer(v, 1, limits[k])
    clean = redact(data)
    intake = {**clean, "schema_version": SCHEMA, "run_id": new_id("run"), "mode": mode, "depth": depth,
              "targets": [{"asset_hint": None, "chain_hint": None, "address_hint": None, **t} for t in clean.get("targets", [])],
              "requested_urls": clean.get("requested_urls", []), "constraints": {"exchange_filter": None, "sector_filter": None,
              "exclusions": [], "user_deadline_at": None, **clean.get("constraints", {})},
              "redactions": ["Credential-shaped/known-secret content removed"] if clean != data else [],
              "received_at": stamp(received), "received_at_basis": "request_timestamp" if "received_at" in data else "first_handling",
              "deadline_at": stamp(deadline), "collection_cutoff_at": stamp(cutoff), "limits": limits}
    root = Path(root)
    need(not root.is_symlink() and not root.exists(), "run directory must be new; never refill a run")
    root.mkdir(parents=True, mode=0o700)
    (root / "captures").mkdir(mode=0o700)
    atomic(root, "intake.json", intake)
    atomic(root, "session.json", {"schema_version": SCHEMA, "helper_version": VERSION, "run_id": intake["run_id"],
           "intake_sha256": digest(encoded(intake)), "limits": limits, "attempts": [], "reservations": [],
           "backoff_until": {}, "last_dispatch": {}, "facts": {}, "status": "collecting"})
    atomic(root, "evidence.json", {"schema_version": SCHEMA, "run_id": intake["run_id"],
           "assets": [], "instruments": [], "captures": [], "evidence": []})
    return {"status": "ok", "run_id": intake["run_id"], "intake": "intake.json"}


class Run:
    """Single writer, crash-persistent precharges. Unknown consumption keeps its whole grant."""
    def __init__(self, root, clock=time.time, sleeper=time.sleep):
        need(not Path(root).is_symlink(), "run directory cannot be a symlink")
        self.root = Path(root).resolve(); self.clock, self.sleep = clock, sleeper

    def __enter__(self):
        self.lock = safe_path(self.root, ".lock").open("a+")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.intake = read_file(safe_path(self.root, "intake.json"))
            self.state = read_file(safe_path(self.root, "session.json"), 64 * MIB)
            self.evidence = read_file(safe_path(self.root, "evidence.json"), 128 * MIB)
            need(self.state["intake_sha256"] == digest(encoded(self.intake)), "immutable intake changed")
            need(self.state["limits"] == self.intake["limits"], "immutable limits changed")
            need(self.evidence["run_id"] == self.state["run_id"] == self.intake["run_id"], "run mismatch")
            self.cutoff = float(epoch(self.intake["collection_cutoff_at"]))
            return self
        except BaseException:
            self.lock.close(); raise

    def __exit__(self, *_):
        self.lock.close()

    def save(self):
        atomic(self.root, "evidence.json", self.evidence)
        atomic(self.root, "session.json", self.state)

    def remaining(self):
        active = [r for r in self.state["reservations"] if r["status"] in ("reserved", "unknown")]
        return {"helper_attempts": self.state["limits"]["helper_attempts"] - sum(a["charged_helper_attempts"] for a in self.state["attempts"]) - sum(r["helper_attempts"] for r in active),
                "body_bytes": self.state["limits"]["body_bytes"] - sum(a["charged_bytes"] for a in self.state["attempts"]) - sum(r["body_bytes"] for r in active)}

    def charge(self, source, operation, fact_id):
        host = SOURCES[source]
        ready = max(float(self.state["backoff_until"].get(host, 0)), float(self.state["last_dispatch"].get(host, 0)) + 1)
        delay = max(0, ready - self.clock())
        if self.clock() + delay >= self.cutoff or min(self.remaining().values()) <= 0:
            return None
        if delay:
            self.sleep(delay)
        if self.clock() >= self.cutoff:
            return None
        byte_grant = min(self.state["limits"]["response_bytes"], self.remaining()["body_bytes"])
        a = {"id": new_id("attempt"), "source_id": source, "operation": operation,
             "fact_id": fact_id, "started_at": stamp(self.clock()), "finished_at": None, "status": "running",
             "http_status": None, "charged_helper_attempts": 1, "charged_tool_operations": 0,
             "response_bytes": None, "charged_bytes": byte_grant, "provider_units": {}, "capture_id": None}
        self.state["attempts"].append(a)
        self.state["last_dispatch"][host] = self.clock()
        atomic(self.root, "session.json", self.state)
        return a


def gap(text, reason, assets=(), instrument=None, captures=(), attempted=True):
    return {"id": new_id("e"), "asset_ids": list(assets), "instrument_id": instrument, "claim_type": "gap",
            "text": text, "capture_ids": list(captures), "input_evidence_ids": [],
            "availability": "unavailable" if attempted else "not_attempted", "reason_code": reason,
            "reason": text, "metric": None, "conflict_ids": [], "metadata": {}}


def observation(text, capture, assets=(), instrument=None, metric=None, metadata=None):
    return {"id": new_id("e"), "asset_ids": list(assets), "instrument_id": instrument,
            "claim_type": "observation", "text": text, "capture_ids": [capture], "input_evidence_ids": [],
            "availability": "observed", "reason_code": None, "reason": None, "metric": metric,
            "conflict_ids": [], "metadata": metadata or {}}


def metric(name, value, unit, scope, observed, retrieved, start=None, end=None, basis="provider_update"):
    return {"name": name, "value": decimal_string(value), "unit": unit, "scope": scope,
            "observed_at": normalized_time(observed), "window_start": start, "window_end": end,
            "time_basis": basis, "freshness": freshness(observed, retrieved, retrieved),
            "formula": None, "precision": None, "metadata": {"source_timestamp": observed}}


def lookup(items, key):
    matches = [x for x in items if x["id"] == key]
    need(len(matches) == 1, "unknown or ambiguous reference")
    return matches[0]


def parameters(request, allowed, required=()):
    p = request.get("parameters", {})
    need(isinstance(p, dict) and set(p) <= set(allowed) and set(required) <= set(p), "invalid operation parameters")
    return p


def symbol(value):
    need(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}", value), "invalid market symbol")
    return value


def build_request(req, evidence):
    need(isinstance(req, dict) and set(req) <= {"source_id", "operation", "asset_ids", "instrument_id", "parameters", "fact_id"}, "unsupported fetch input")
    source, op = req.get("source_id"), req.get("operation")
    need(source in SOURCES and op in ("markets", "identity", "ohlcv", "book"), "unsupported adapter/operation")
    assets = req.get("asset_ids", [])
    need(isinstance(assets, list) and all(isinstance(x, str) for x in assets), "invalid asset references")
    for a in assets:
        lookup(evidence["assets"], a)
    iid = req.get("instrument_id")
    instrument = lookup(evidence["instruments"], iid) if iid else None
    query = {}
    if source in ("coinmarketcap", "coingecko"):
        need(op == "markets" and not assets and not iid, "aggregators implement markets only")
        if source == "coinmarketcap":
            p = parameters(req, ("start", "limit"))
            query = {"start": integer(p.get("start", 1), 1, 10001), "limit": integer(p.get("limit", 100), 1, 250), "convert": "USD"}
            path = "/public-api/v3/cryptocurrency/listings/latest"
        else:
            p = parameters(req, ("page", "per_page", "ids"))
            query = {"page": integer(p.get("page", 1), 1, 40), "per_page": integer(p.get("per_page", 100), 1, 250),
                     "vs_currency": "usd", "order": "market_cap_desc", "sparkline": "false", "price_change_percentage": "24h,7d,30d"}
            if "ids" in p:
                need(isinstance(p["ids"], list) and 1 <= len(p["ids"]) <= 50, "invalid provider IDs")
                need(all(isinstance(x, str) and re.fullmatch(r"[a-z0-9-]{1,100}", x) for x in p["ids"]), "invalid CoinGecko ID")
                query["ids"] = ",".join(p["ids"])
            path = "/api/v3/coins/markets"
    elif op == "identity":
        need(len(assets) == 1 and not iid, "product mapping needs one explicitly selected asset")
        p = parameters(req, ("product_id", "base", "quote"), ("product_id", "base", "quote"))
        for field in p:
            symbol(p[field])
        asset = lookup(evidence["assets"], assets[0])
        need(asset["symbol"].upper() == p["base"].upper(), "selected asset and base differ")
        query = {"pair": p["product_id"]} if source == "kraken" else {}
        path = "/0/public/AssetPairs" if source == "kraken" else "/products/" + p["product_id"]
    else:
        need(instrument and instrument["venue"] == source and assets == [instrument["asset_id"]], "instrument/asset/venue mismatch")
        need(instrument["status"] == "online", "market is not ordinary active spot trading")
        pid = instrument["venue_product_id"]
        if op == "ohlcv":
            p = parameters(req, ("interval_seconds", "start", "end"), ("interval_seconds", "start", "end"))
            seconds = integer(p["interval_seconds"], 60, 604800)
            need(epoch(p["start"]) < epoch(p["end"]), "unordered candle window")
            if source == "kraken":
                need(seconds in (60, 300, 900, 1800, 3600, 14400, 86400), "unsupported Kraken interval")
                path = "/0/public/OHLC"; query = {"pair": pid, "interval": seconds // 60, "since": int(epoch(p["start"]))}
            else:
                need(seconds in (60, 300, 900, 3600, 21600, 86400), "unsupported Coinbase interval")
                need(epoch(p["end"]) - epoch(p["start"]) <= seconds * 300, "Coinbase window exceeds 300 intervals")
                path = "/products/" + pid + "/candles"
                query = {"granularity": seconds, "start": normalized_time(p["start"]), "end": normalized_time(p["end"])}
        else:
            p = parameters(req, ("count",) if source == "kraken" else ("level",))
            if source == "kraken":
                query = {"pair": pid, "count": integer(p.get("count", 100), 1, 500)}; path = "/0/public/Depth"
            else:
                level = p.get("level", 2); need(type(level) is int and level in (1, 2), "only aggregate Coinbase levels 1/2 supported")
                query = {"level": level}; path = "/products/" + pid + "/book"
    url = "https://" + SOURCES[source] + path + ("?" + urlencode(query) if query else "")
    fact_id = req.get("fact_id", digest(encoded({"source": source, "operation": op, "assets": assets, "instrument": iid, "parameters": p})))
    need(isinstance(fact_id, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", fact_id), "invalid fact ID")
    return url, fact_id


@contextmanager
def hard_deadline(seconds):
    """Main-process watchdog also interrupts DNS/TLS; no detached thread can continue sending."""
    need(seconds > 0 and hasattr(signal, "setitimer"), "deadline unavailable")
    previous = signal.getsignal(signal.SIGALRM)
    need(signal.getitimer(signal.ITIMER_REAL)[0] == 0, "nested network deadline")
    def expired(*_):
        raise TimeoutError("request deadline")
    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0); signal.signal(signal.SIGALRM, previous)


def http_get(url, timeout, byte_limit):
    """Fixed-host HTTPS, no proxies/cookies/auth/redirects; connect only to checked public IPs."""
    parts = urlsplit(url)
    need(parts.scheme == "https" and parts.hostname in SOURCES.values() and not parts.username
         and not parts.password and not parts.fragment and parts.port in (None, 443), "unapproved URL")
    connection = None
    with hard_deadline(timeout):
        addresses = socket.getaddrinfo(parts.hostname, 443, type=socket.SOCK_STREAM)
        need(addresses and all(ipaddress.ip_address(a[4][0]).is_global for a in addresses), "non-public destination")
        family, socktype, proto, _, address = addresses[0]
        raw_socket = socket.socket(family, socktype, proto)
        raw_socket.settimeout(timeout)
        try:
            raw_socket.connect(address)
            connection = http.client.HTTPSConnection(parts.hostname, timeout=timeout)
            connection.sock = ssl.create_default_context().wrap_socket(raw_socket, server_hostname=parts.hostname)
            connection.request("GET", parts.path + ("?" + parts.query if parts.query else ""),
                               headers={"Accept": "application/json", "Accept-Encoding": "identity", "User-Agent": "crypto-research/" + VERSION})
            response = connection.getresponse()
            # A full-sized read is conservatively incomplete; no over-grant detection byte is sent/read.
            body = response.read(byte_limit)
            headers = {k.lower(): v for k, v in response.getheaders()
                       if k.lower() in ("date", "age", "content-type", "content-encoding", "retry-after")}
            incomplete = len(body) >= byte_limit or response.length not in (None, 0)
            return {"status": response.status, "headers": headers, "body": body, "truncated": incomplete}
        finally:
            if connection:
                connection.close()
            raw_socket.close()


def retry_after(value, now):
    try:
        if value and value.isdigit():
            return now + min(int(value), 86400)
        if value:
            date = email.utils.parsedate_to_datetime(value)
            need(date.tzinfo is not None, "undated retry hint")
            return max(now, date.timestamp())
    except (ValueError, TypeError, OverflowError):
        pass
    return now + 60


def normalize_markets(source, payload, capture, retrieved):
    if source == "coinmarketcap":
        need(isinstance(payload, dict) and isinstance(payload.get("status"), dict), "missing CMC status")
        code = payload["status"].get("error_code")
        need(type(code) in (str, int) and str(code) == "0", "CMC API error")
        rows = payload.get("data")
    else:
        rows = payload
    need(isinstance(rows, list) and len(rows) <= 1000, "invalid market page")
    assets, evidence, seen = [], [], set()
    for row in rows:
        need(isinstance(row, dict), "invalid asset row")
        pid = row.get("id")
        need((type(pid) is int and pid > 0) if source == "coinmarketcap" else
             (isinstance(pid, str) and re.fullmatch(r"[a-z0-9-]{1,100}", pid)), "invalid provider asset ID")
        aid = source + ":" + str(pid)
        need(aid not in seen, "duplicate asset ID on page"); seen.add(aid)
        need(isinstance(row.get("name"), str) and row["name"] and isinstance(row.get("symbol"), str) and row["symbol"], "asset lacks labels")
        e = observation("Provider listing identity; target/deployment linkage requires separate review.", capture, [aid], metadata={"provider_id": str(pid)})
        asset = {"id": aid, "name": row["name"], "symbol": row["symbol"].upper(),
                 "kind": "native" if NATIVE_IDS.get(aid) == row["symbol"].upper() else "unresolved",
                 "identity_status": "verified", "provider_ids": {source: str(pid)}, "deployments": [],
                 "official_urls": [], "identity_evidence_ids": [e["id"]], "aliases": [],
                 "metadata": {"identity_scope": "provider_listing_only", "asset_updated_at": row.get("last_updated"),
                              "date_added": row.get("date_added"), "slug": row.get("slug")}}
        assets.append(asset); evidence.append(e)
        if source == "coinmarketcap":
            quotes = row.get("quote")
            need(isinstance(quotes, list), "CMC v3 quote must be an array")
            quotes = [q for q in quotes if isinstance(q, dict) and q.get("symbol") == "USD"]
            need(len(quotes) == 1, "missing/ambiguous USD quote")
            q = quotes[0]; observed = q.get("last_updated")
            values = {"spot_price": q.get("price"), "market_cap": q.get("market_cap"), "volume_24h": q.get("volume_24h"),
                      "return_24h_reported": q.get("percent_change_24h"), "return_7d_reported": q.get("percent_change_7d"),
                      "return_30d_reported": q.get("percent_change_30d")}
        else:
            observed = row.get("last_updated")
            values = {"spot_price": row.get("current_price"), "market_cap": row.get("market_cap"), "volume_24h": row.get("total_volume"),
                      "return_24h_reported": row.get("price_change_percentage_24h_in_currency"), "return_7d_reported": row.get("price_change_percentage_7d_in_currency"),
                      "return_30d_reported": row.get("price_change_percentage_30d_in_currency")}
        if observed is not None:
            normalized_time(observed)
        values.update({k: row.get(k) for k in ("circulating_supply", "total_supply", "max_supply")})
        for name, value in values.items():
            # Supply belongs to the asset record, not the independently updated price quote.
            value_observed = row.get("last_updated") if name.endswith("supply") else observed
            unit = "percent" if name.startswith("return_") else asset["symbol"] if name.endswith("supply") else "USD"
            if value is None:
                missing = gap(name + " not provided", "no_data", [aid], captures=[capture])
                missing["metric"] = {**metric(name, "0", unit, source, value_observed, retrieved), "value": None, "freshness": "unknown"}
                evidence.append(missing); continue
            d = number(value)
            need(name.startswith("return_") or d >= 0, "negative price/supply/volume")
            need(name != "spot_price" or d > 0, "nonpositive current price")
            e = observation("Provider-reported " + name + "; aggregate volume scope is not verified spot turnover.", capture, [aid],
                            metric=metric(name, d, unit, source, value_observed, retrieved))
            e["claim_type"] = "source_claim"
            if value_observed and epoch(value_observed) > epoch(retrieved) + 300:
                e["metadata"]["clock_conflict"] = True
            if name.endswith("supply"):
                e["metric"]["freshness"] = "historical" if value_observed and not e["metadata"].get("clock_conflict") else "unknown"
            evidence.append(e)
    return assets, evidence


def normalize_product(source, payload, req, capture):
    p = req["parameters"]; aid = req["asset_ids"][0]
    if source == "kraken":
        need(isinstance(payload, dict) and payload.get("error") == [] and isinstance(payload.get("result"), dict), "Kraken product error")
        matches = [(k, v) for k, v in payload["result"].items() if isinstance(v, dict)
                   and p["product_id"] in (k, v.get("altname"), v.get("wsname"))]
        need(len(matches) == 1, "Kraken product mapping unresolved")
        key, row = matches[0]
        need(isinstance(row.get("wsname"), str) and row["wsname"].count("/") == 1, "missing Kraken display mapping")
        base, quote = row["wsname"].split("/")
        base = "BTC" if base == "XBT" else base
        status = row.get("status"); pid = row.get("altname")
        symbol(pid)
        metadata = {"result_key": key, "raw_base": row.get("base"), "raw_quote": row.get("quote"), "wsname": row["wsname"]}
    else:
        need(isinstance(payload, dict) and payload.get("id") == p["product_id"], "Coinbase product mismatch")
        base, quote, pid = payload.get("base_currency"), payload.get("quote_currency"), payload["id"]
        flags = ("trading_disabled", "cancel_only", "post_only", "limit_only", "auction_mode")
        need(all(type(payload.get(f)) is bool for f in flags), "missing Coinbase trading flags")
        status = "restricted" if any(payload[f] for f in flags) else payload.get("status")
        metadata = {f: payload[f] for f in flags}
    need(base == p["base"] and quote == p["quote"], "product/base/quote mismatch")
    need(isinstance(status, str) and status, "missing market status")
    iid = source + ":" + pid
    e = observation("Exchange product identity/status, not proof of regional access or deployment identity.", capture, [aid], iid)
    inst = {"id": iid, "asset_id": aid, "venue": source, "venue_product_id": pid, "market_type": "spot", "base": base,
            "quote": quote, "status": status, "status_evidence_ids": [e["id"]], "observed_at": None,
            "contract_multiplier": None, "funding_interval_seconds": None,
            "metadata": {**metadata, "mapping_basis": "explicit_provider_selection_and_exchange_symbols", "deployment_verified": False}}
    return inst, e


def venue_result(source, payload, instrument):
    if source == "kraken":
        need(isinstance(payload, dict) and payload.get("error") == [] and isinstance(payload.get("result"), dict), "Kraken API error")
        key = instrument["metadata"]["result_key"]
        need(key in payload["result"], "wrong Kraken instrument")
        return payload["result"][key]
    return payload


def normalize_candles(source, payload, inst, req, capture, started, retrieved):
    rows = venue_result(source, payload, inst)
    need(isinstance(rows, list) and len(rows) <= 10000, "invalid candle rows")
    p = req["parameters"]; interval = p["interval_seconds"]
    start, end = epoch(p["start"]), epoch(p["end"])
    parsed, excluded, conflicts = {}, [], []
    for row in rows:
        need(isinstance(row, list) and len(row) == (8 if source == "kraken" else 6), "invalid candle field width")
        t = integer(row[0], 0, 4_102_444_800)
        need(t % interval == 0, "unaligned candle interval")
        indices = (1, 2, 3, 4, 6) if source == "kraken" else (3, 2, 1, 4, 5)
        op, hi, lo, close, vol = [number(row[i]) for i in indices]
        need(0 < lo <= op <= hi and lo <= close <= hi and vol >= 0, "invalid OHLC/volume")
        r = {"start": stamp(t), "end": stamp(t + interval), "open": decimal_string(op), "high": decimal_string(hi),
             "low": decimal_string(lo), "close": decimal_string(close), "volume": decimal_string(vol), "closed_at_collection": True}
        if t in parsed and parsed[t] != r:
            conflicts.append(t)
        parsed[t] = r
    newest = max(parsed) if parsed else None
    cutoff = min(epoch(started), end, Decimal(newest)) if newest is not None else min(epoch(started), end)
    eligible = []
    for t, row in sorted(parsed.items()):
        if t in conflicts or t < start or t + interval > cutoff:
            excluded.append({"start": row["start"], "reason": "conflicting_duplicate" if t in conflicts else "outside_window_or_unfinished"})
        else:
            eligible.append(row)
    times = [int(epoch(r["start"])) for r in eligible]
    holes = [{"after": stamp(a), "before": stamp(b)} for a, b in zip(times, times[1:]) if b - a != interval]
    latest_expected = (int(min(epoch(started), end)) // interval) * interval
    covered = bool(eligible) and not holes and not conflicts and epoch(eligible[-1]["end"]) == latest_expected
    return observation("Completed candles with collection-time finality; gaps are not padded.", capture, [inst["asset_id"]], inst["id"],
        metadata={"kind": "ohlcv", "rows": eligible, "excluded_rows": excluded, "interval_seconds": interval,
                  "window_start": normalized_time(p["start"]), "window_end": normalized_time(p["end"]),
                  "quote": inst["quote"], "base": inst["base"], "source": source, "capture_id": capture,
                  "cursor": payload["result"].get("last") if source == "kraken" else None,
                  "closure_cutoff_at": stamp(cutoff), "closure_basis": "exclude_newest_and_bound_by_request_start",
                  "observed_at": None, "retrieved_at": retrieved, "gaps": holes, "conflicting_intervals": [stamp(t) for t in conflicts],
                  "through_latest_closed": covered, "row_count_warning": len(rows) > (720 if source == "kraken" else 300)})


def normalize_book(source, payload, inst, capture, retrieved):
    book = venue_result(source, payload, inst)
    need(isinstance(book, dict), "invalid book")
    if source == "coinbase":
        need(book.get("auction_mode") is False, "auction/unknown-mode book")
    sides = {}
    for side in ("bids", "asks"):
        rows = book.get(side)
        need(isinstance(rows, list) and 0 < len(rows) <= 10000, "empty/missing/oversized book")
        values = []
        for row in rows:
            need(isinstance(row, list) and len(row) == 3, "invalid book level")
            price, size = number(row[0]), number(row[1])
            need(price > 0 and size > 0, "invalid live book level")
            third = integer(row[2], 0, 4_102_444_800)
            values.append({"price": decimal_string(price), "size": decimal_string(size),
                           "updated_at": stamp(third) if source == "kraken" else None,
                           "order_count": third if source == "coinbase" else None})
        prices = [number(v["price"]) for v in values]
        need(len(prices) == len(set(prices)) and prices == sorted(prices, reverse=side == "bids"), "unordered/duplicate book levels")
        sides[side] = values
    need(number(sides["bids"][0]["price"]) < number(sides["asks"][0]["price"]), "crossed/locked book")
    observed = normalized_time(book.get("time")) if source == "coinbase" else None
    return observation("Captured aggregate book slice; quantity and timing scope are explicit.", capture, [inst["asset_id"]], inst["id"],
        metadata={"kind": "book", **sides, "quote": inst["quote"], "base": inst["base"], "source": source,
                  "observed_at": observed, "source_timestamp": book.get("time"), "retrieved_at": retrieved,
                  "freshness": freshness(observed, retrieved, retrieved), "contiguous": True,
                  "sequence": book.get("sequence"), "capture_id": capture})


def merge_identity(collection, item):
    old = next((x for x in collection if x["id"] == item["id"]), None)
    if old is None:
        collection.append(item); return
    stable = ("asset_id", "base", "quote", "venue_product_id") if "venue" in item else ("symbol", "name", "provider_ids")
    need(all(old[k] == item[k] for k in stable), "identity changed; migration requires explicit resolution")
    refs = "status_evidence_ids" if "venue" in item else "identity_evidence_ids"
    item[refs] = list(dict.fromkeys(old[refs] + item[refs]))
    collection[collection.index(old)] = item


def fetch(run, req, allow_network=False, transport=None):
    url, fact_id = build_request(req, run.evidence)
    source, operation = req["source_id"], req["operation"]
    transport = http_get if transport is None else transport
    signature = {"operation": operation, "asset_ids": req.get("asset_ids", [])}
    if operation == "ohlcv":
        signature["window"] = req["parameters"]
    fact = run.state["facts"].get(fact_id)
    if fact:
        need(fact["signature"] == signature, "fact ID reused for different scope")
    else:
        fact = {"signature": signature, "sources": [], "retries": 0, "status": "pending"}
        run.state["facts"][fact_id] = fact
    assets, iid = req.get("asset_ids", []), req.get("instrument_id")
    def stop(reason, text, attempted=False):
        e = gap(text, reason, assets, iid, attempted=attempted); run.evidence["evidence"].append(e)
        run.save(); return {"status": "partial", "reason_code": reason, "evidence_ids": [e["id"]]}
    if not allow_network:
        return stop("host_denied", "Live collection requires --allow-network.")
    if source in fact["sources"] or len(fact["sources"]) >= 2 or fact["status"] == "complete":
        return stop("budget_stop", "This fact already used its source or alternate allowance; inspect the saved outcome.")
    fact["sources"].append(source)
    while True:
        attempt = run.charge(source, operation, fact_id)
        if not attempt:
            return stop("budget_stop", "Collection deadline, request grant, byte grant or source backoff prevents dispatch.")
        cid = new_id("capture"); attempt["capture_id"] = cid
        packet, body, failure, transient = None, None, None, False
        try:
            packet = transport(url, min(15, run.cutoff - run.clock()), attempt["charged_bytes"])
            body = packet["body"]
            need(isinstance(body, bytes) and len(body) <= attempt["charged_bytes"], "transport exceeded byte grant")
            attempt["response_bytes"] = len(body); attempt["charged_bytes"] = len(body)
            attempt["http_status"] = packet["status"]
            status = packet["status"]
            if status == 429:
                failure, transient = "rate_limited", True
                run.state["backoff_until"][SOURCES[source]] = retry_after(packet["headers"].get("retry-after"), run.clock())
            elif status in (401, 403):
                failure = "auth_required" if status == 401 else "host_denied"
            elif status in (408, 500, 502, 503, 504):
                failure, transient = "transport_error", True
            elif status != 200:
                failure = "unsupported" if 300 <= status < 400 else "transport_error"
            elif packet.get("truncated") or packet["headers"].get("content-encoding", "identity") not in ("identity", ""):
                failure = "invalid_payload"
        except PermissionError:
            failure, transient = "host_denied", False
        except (TimeoutError, ConnectionError, socket.gaierror, OSError, http.client.HTTPException):
            failure, transient = "transport_error", True
        except Invalid:
            failure = "invalid_payload"
        retrieved = stamp(run.clock()); attempt["finished_at"] = retrieved
        artifact = None; saved = None; changed = False
        if body is not None:
            # All adapters are public. Still redact echoed known secrets before saving bytes.
            raw_text = body.decode("utf-8", errors="replace")
            scrubbed = redact(raw_text); changed = scrubbed != raw_text
            saved = scrubbed.encode("utf-8") if changed else body
            artifact = "captures/" + cid + ".body"
            path = safe_path(run.root, artifact)
            with path.open("xb") as handle:
                handle.write(saved)
        capture = {"id": cid, "source_id": source, "url": url, "retrieved_at": retrieved,
                   "http_status": attempt["http_status"], "outcome": "failed" if failure else "usable", "transport": "http",
                   "artifact_path": artifact, "sha256": digest(saved) if saved is not None else None,
                   "bytes": len(saved) if saved is not None else None, "truncated": packet.get("truncated", False) if packet else False,
                   "attempt_ids": [attempt["id"]], "upstream_ids": [],
                   "metadata": {"extraction_basis": "redacted_response_bytes" if changed else "raw_bytes",
                                "headers": redact(packet["headers"]) if packet else {}, "request_started_at": attempt["started_at"]}}
        if changed:
            failure, transient = "invalid_payload", False
        produced = []
        if not failure:
            try:
                payload = decode(body)
                if operation == "markets":
                    new_assets, produced = normalize_markets(source, payload, cid, retrieved)
                    if source == "coinmarketcap":
                        credits = payload["status"].get("credit_count")
                        attempt["provider_units"]["reported_credits"] = decimal_string(credits) if credits is not None else None
                    # Validate all merges first so an invalid page cannot partially mutate identity.
                    merged = json.loads(encoded(run.evidence["assets"]))
                    for a in new_assets:
                        merge_identity(merged, a)
                    run.evidence["assets"] = merged
                    if "ids" not in req.get("parameters", {}):
                        params = req.get("parameters", {})
                        limit = params.get("limit", 100) if source == "coinmarketcap" else params.get("per_page", 100)
                        offset = params.get("start", 1)-1 if source == "coinmarketcap" else (params.get("page", 1)-1)*limit
                        need(len(new_assets) <= limit, "provider page exceeds requested size")
                        produced.append(observation("Bounded provider market-cap page; listing order and population are provider claims.", cid, [a["id"] for a in new_assets], metadata={
                            "kind": "universe_page", "source_id": source, "basis": "market_cap", "offset": offset, "limit": limit,
                            "asset_ids": [a["id"] for a in new_assets], "observed_at": retrieved, "exhausted": len(new_assets) < limit}))
                    if not new_assets:
                        produced.append(gap("Provider returned an empty market page.", "no_data", captures=[cid]))
                elif operation == "identity":
                    inst, e = normalize_product(source, payload, req, cid)
                    merge_identity(run.evidence["instruments"], inst); produced = [e]
                else:
                    inst = lookup(run.evidence["instruments"], iid)
                    e = normalize_candles(source, payload, inst, req, cid, attempt["started_at"], retrieved) if operation == "ohlcv" else normalize_book(source, payload, inst, cid, retrieved)
                    produced = [e]
                    if operation == "ohlcv" and not e["metadata"]["rows"]:
                        produced.append(gap("No completed candles in the requested window.", "no_data", assets, iid, [cid]))
                    elif operation == "ohlcv" and (e["metadata"]["gaps"] or e["metadata"]["conflicting_intervals"] or
                            not e["metadata"]["through_latest_closed"] or epoch(e["metadata"]["rows"][0]["start"]) > epoch(req["parameters"]["start"])):
                        produced.append(gap("Requested candle history is incomplete, delayed or conflicting; retained rows are usable only within their coverage.", "no_data", assets, iid, [cid]))
            except (Invalid, KeyError, TypeError, IndexError, OverflowError):
                failure, transient = "invalid_payload", False
        if failure:
            capture["outcome"] = "unusable" if attempt["http_status"] == 200 else "failed"
            produced = [gap("Source operation did not supply usable evidence: " + failure + ".", failure, assets, iid, [cid])]
        run.evidence["captures"].append(capture); run.evidence["evidence"].extend(produced)
        attempt["status"] = "failed" if failure else "complete"
        partial = bool(failure or any(e["availability"] != "observed" for e in produced))
        fact["status"] = "partial" if partial else "complete"
        if transient and fact["retries"] == 0:
            fact["retries"] = 1; run.save(); continue
        run.save()
        return {"status": "partial" if partial else "ok", "reason_code": failure or ("no_data" if partial else None),
                "capture_id": cid, "evidence_ids": [e["id"] for e in produced]}


def resolve_asset(query, candidates, provider_id=None, chain=None, address=None):
    """Selection only. A ticker never establishes cross-provider or deployment equivalence."""
    need(isinstance(query, str) and query.strip(), "identity query required")
    matches = [a for a in candidates if query.casefold() in (a["name"].casefold(), a["symbol"].casefold(), a["id"].casefold())]
    if provider_id:
        matches = [a for a in candidates if a["id"] == provider_id]
    if chain or address:
        need(chain and address, "chain and address must be paired")
        matches = [a for a in matches if any(d["chain"] == chain and d["address"] == address and d["status"] == "verified" for d in a["deployments"])]
    explicit = provider_id or (matches[0]["id"] if len(matches) == 1 and query == matches[0]["id"] else None)
    return {"status": "resolved" if len(matches) == 1 and explicit else "ambiguous" if len(matches) > 1 else "candidate" if matches else "unresolved",
            "asset_id": matches[0]["id"] if len(matches) == 1 and explicit else None,
            "candidate_ids": [a["id"] for a in matches], "deployment_verified": bool(chain and address and len(matches) == 1)}


def series_return(evidence, start, end):
    m = evidence["metadata"]
    need(m.get("kind") == "ohlcv", "return needs a candle series")
    need(epoch(start) < epoch(end), "return window is unordered")
    rows = [r for r in m["rows"] if epoch(start) <= epoch(r["end"]) <= epoch(end)]
    need(rows and rows[0]["end"] == normalized_time(start) and rows[-1]["end"] == normalized_time(end), "return endpoints missing")
    need(all(r["closed_at_collection"] for r in rows), "unfinished input")
    need(all(epoch(b["end"]) - epoch(a["end"]) == m["interval_seconds"] for a, b in zip(rows, rows[1:])), "return crosses missing intervals")
    with localcontext() as ctx:
        ctx.prec = 50
        value = 100 * (number(rows[-1]["close"]) / number(rows[0]["close"]) - 1)
    return {"value": decimal_string(value), "unit": "percent", "quote": m["quote"], "window_start": normalized_time(start),
            "window_end": normalized_time(end), "input_evidence_ids": [evidence["id"]], "formula": "return_percent/v1", "precision_digits": 50}


def relative_return(asset, benchmark):
    need(all(asset[k] == benchmark[k] for k in ("quote", "window_start", "window_end", "unit")) and asset["unit"] == "percent", "incompatible return windows/currencies/units")
    with localcontext() as ctx:
        ctx.prec = 50
        denominator = 1 + number(benchmark["value"]) / 100
        need(denominator > 0, "invalid benchmark denominator")
        value = 100 * ((1 + number(asset["value"]) / 100) / denominator - 1)
    return {**asset, "value": decimal_string(value), "input_evidence_ids": asset["input_evidence_ids"] + benchmark["input_evidence_ids"], "formula": "relative_return_percent/v1"}


def book_calculations(evidence, band_bps=100):
    m = evidence["metadata"]; need(m.get("kind") == "book", "book evidence required")
    integer(band_bps, 1, 1000)
    with localcontext() as ctx:
        ctx.prec = 50
        bid, ask = number(m["bids"][0]["price"]), number(m["asks"][0]["price"])
        need(0 < bid < ask, "invalid spread")
        mid = (bid + ask) / 2; low, high = mid * (1 - Decimal(band_bps) / 10000), mid * (1 + Decimal(band_bps) / 10000)
        depths = {side: decimal_string(sum((number(r["price"]) * number(r["size"]) for r in m[side]
                   if low <= number(r["price"]) <= high), Decimal(0))) for side in ("bids", "asks")}
        complete = bool(m["contiguous"] and number(m["bids"][-1]["price"]) <= low and number(m["asks"][-1]["price"]) >= high)
        return {"midquote": decimal_string(mid), "spread_bps": decimal_string(10000 * (ask - bid) / mid),
                "depth": depths, "depth_unit": m["quote"], "band_bps": band_bps,
                "depth_scope": "complete_band" if complete else "captured_lower_bound", "observed_at": m["observed_at"],
                "input_evidence_ids": [evidence["id"]], "formula": "book_metrics/v1", "precision_digits": 50}


def ratio(numerator, denominator):
    a, b = numerator["metric"], denominator["metric"]
    need(a and b and numerator["availability"] == denominator["availability"] == "observed", "missing ratio inputs")
    need(all(a[k] == b[k] for k in ("unit", "window_start", "window_end", "observed_at")), "incompatible ratio units/periods")
    need(a["observed_at"] is not None or (a["window_start"] is not None and a["window_end"] is not None), "unknown ratio periods")
    need(number(b["value"]) != 0, "zero ratio denominator")
    with localcontext() as ctx:
        ctx.prec = 50
        value = number(a["value"]) / number(b["value"])
    return {"value": decimal_string(value), "unit": "ratio", "window_start": a["window_start"], "window_end": a["window_end"],
            "observed_at": a["observed_at"], "input_evidence_ids": [numerator["id"], denominator["id"]], "formula": "ratio/v1", "precision_digits": 50}


def independent_lineage(captures):
    known = [set(c["upstream_ids"]) for c in captures]
    return "unknown" if any(not x for x in known) else "shared" if any(a & b for i, a in enumerate(known) for b in known[i+1:]) else "distinct_known_upstreams"


def calculate(run, data):
    need(isinstance(data, dict) and set(data) <= {"operation", "evidence_ids", "start", "end", "band_bps"}, "invalid calculation input")
    refs = [lookup(run.evidence["evidence"], i) for i in data["evidence_ids"]]
    op = data["operation"]
    if op == "return" and len(refs) == 1:
        result = series_return(refs[0], data["start"], data["end"])
    elif op == "relative_return" and len(refs) == 2:
        result = relative_return(*(series_return(e, data["start"], data["end"]) for e in refs))
    elif op == "book" and len(refs) == 1:
        result = book_calculations(refs[0], data.get("band_bps", 100))
    elif op == "ratio" and len(refs) == 2:
        result = ratio(*refs)
    else:
        raise Invalid("unsupported calculation or input count")
    row = {"id": new_id("e"), "asset_ids": list(dict.fromkeys(a for e in refs for a in e["asset_ids"])),
           "instrument_id": refs[0]["instrument_id"] if len(refs) == 1 else None, "claim_type": "calculation",
           "text": "Deterministic " + op + "; observed data scope and timing remain binding.",
           "capture_ids": [], "input_evidence_ids": [e["id"] for e in refs], "availability": "observed",
           "reason_code": None, "reason": None, "metric": None, "conflict_ids": [],
           "metadata": {"kind": "calculation", "operation": op, "result": result, "formula": result["formula"]}}
    run.evidence["evidence"].append(row); run.save()
    return {"status": "ok", "evidence_id": row["id"], "calculation": result}


def inspect_run(run, as_of=None):
    as_of = as_of or stamp(run.clock()); epoch(as_of)
    facts = json.loads(encoded(run.evidence))
    for e in facts["evidence"]:
        m = e.get("metric")
        if m and m["freshness"] != "historical":
            cap = lookup(facts["captures"], e["capture_ids"][0]) if e["capture_ids"] else None
            if cap:
                m["freshness"] = freshness(m["observed_at"], cap["retrieved_at"], as_of)
        if e["metadata"].get("kind") == "book":
            m = e["metadata"]; m["freshness"] = freshness(m["observed_at"], m["retrieved_at"], as_of)
        if e["metadata"].get("kind") == "ohlcv":
            m = e["metadata"]; latest = (int(epoch(as_of)) // m["interval_seconds"]) * m["interval_seconds"]
            m["through_latest_closed"] = bool(m["rows"] and not m["gaps"] and not m["conflicting_intervals"] and epoch(m["rows"][-1]["end"]) == latest)
    return {"status": "ok", "helper_version": VERSION, "as_of": as_of, "remaining": run.remaining(), "session": run.state, "evidence": facts}


# Run the maintained configuration functions in an isolated Python process. No collector is invoked;
# imports cannot collide between specialist modules and secret-bearing return fields never leave it.
PREFLIGHT_CODE = r'''
import json,os,sys
from types import SimpleNamespace
from urllib.parse import urlsplit,parse_qs
sys.path.insert(0,sys.argv[1]); q=json.load(sys.stdin)
try:
 if q['family']=='evm':
  import rpc_collect as m
  a=SimpleNamespace(provider=q['provider'],chain_id=q['chain_id'],rpc_url_env='ROBINHOOD_DRPC_URL',auth_env=None,auth_header='Authorization',allow_network=q['allow_network'],cost_policy=None,allow_paid=False)
  route=m.provider_availability(a); url,origin=m.selected_endpoint(a)
  configured=origin=='configured'; selected='drpc' if m.is_drpc_host(urlsplit(url).hostname) else 'public'
  match=(not configured) or q.get('configured_chain_id')==q['chain_id']
 else:
  import solana_broad_collect as m
  c=m.public_config(allow_network=q['allow_network'],provider=q['provider'])
  route=c['preflight']; selected=c['provider']; configured=True
  parts=urlsplit(c['url']); match=selected!='drpc' or parts.path.rstrip('/')=='/solana' or parse_qs(parts.query).get('network')==['solana']
 print(json.dumps({'status':route['status'],'reason':route.get('reason'),'provider':selected,'chain_context_matches':match,'network_requests':0,'provider_tested':False}))
except Exception:
 print(json.dumps({'status':'unavailable','reason':'configuration_or_invocation_invalid','network_requests':0,'provider_tested':False}))
'''


def provider_preflight(request, runner=subprocess.run):
    need(isinstance(request, dict) and set(request) <= {"family", "chain_id", "configured_chain_id", "provider", "allow_network", "policy_reviewed"}, "invalid provider request")
    family = request.get("family"); need(family in ("evm", "solana"), "unsupported specialist")
    provider = request.get("provider", "auto"); need(provider in ("auto", "public", "drpc"), "invalid provider")
    need(type(request.get("allow_network", False)) is bool, "invalid network flag")
    if family == "evm":
        integer(request.get("chain_id"), 1, 2**63-1)
        if request.get("configured_chain_id") is not None:
            integer(request["configured_chain_id"], 1, 2**63-1)
        need(request.get("policy_reviewed") is True, "read current provider_context.py --policy before provider check")
    if not request.get("allow_network", False):
        return {"status": "unavailable", "reason": "host_denied", "network_requests": 0, "provider_tested": False}
    sibling = Path(__file__).resolve().parents[2] / ("crypto-evm-token-due-diligence" if family == "evm" else "crypto-solana-token-due-diligence") / "scripts"
    if not sibling.is_dir():
        return {"status": "unavailable", "reason": "specialist_missing", "network_requests": 0, "provider_tested": False}
    try:
        result = runner([sys.executable, "-c", PREFLIGHT_CODE, str(sibling)],
                        input=json.dumps({**request, "provider": provider}), text=True, capture_output=True,
                        timeout=15, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        need(result.returncode == 0, "provider preflight failed")
        output = decode(result.stdout.encode())
        need(output.get("network_requests") == 0 and output.get("provider_tested") is False, "unexpected provider outcome")
        if output.get("chain_context_matches") is False:
            output.update(status="unavailable", reason="chain_context_mismatch")
        return output
    except (Invalid, OSError, subprocess.SubprocessError):
        return {"status": "unavailable", "reason": "provider_check_failed", "network_requests": 0, "provider_tested": False}


def handoff(run, request, runner=subprocess.run):
    route = provider_preflight(request, runner)
    family = request["family"]
    requirement = {"helper_attempts": 240 if route.get("provider") == "drpc" else 120,
                   "body_bytes": 64 * MIB, "response_bytes": None} if family == "solana" else {
                   "helper_attempts": None, "body_bytes": None, "response_bytes": 16_000_000}
    record = {"id": new_id("handoff"), "family": family, "provider_check": route,
              "received_at": run.intake["received_at"], "deadline_at": run.intake["deadline_at"],
              "collection_cutoff_at": run.intake["collection_cutoff_at"], "required_grant": requirement,
              "remaining_grant": run.remaining(), "status": "not_attempted", "helper_attempts": 0,
              "body_bytes": 0, "reason_code": "budget_incompatible" if route["status"] == "ready" else route.get("reason", "unsupported"),
              "result": {"status": "unavailable", "evidence_ids": [], "consumption": {"helper_attempts": 0, "body_bytes": 0},
                         "reason": "No supported broad-collector interface enforces all parent grants; no child launched."}}
    run.state["reservations"].append(record); run.save()
    return {"status": "partial", "handoff": record}


# Screening version 1.0.0: heuristics, never an execution-liquidity or investment score.
SCREEN_VERSION = "1.0.0"
SCREEN_DEFAULTS = {"history_days": 90, "spot_volume_usd": "2000000", "pair_volume_usd": "250000"}


def screening(run, data, as_of=None, ev=None):
    """Pure bounded screen from saved evidence; no network, automatic ranking or budget refill."""
    # Import only at the CLI boundary; report validation passes its already validated graph.
    if ev is None:
        from report import Evidence
        ev = Evidence(run)
    from report import fields, array, refs, text
    need(run.intake["mode"] == "discovery", "screen requires discovery intake")
    fields(data, {"requested_universe", "pages", "facts", "deduplications", "lead_order", "limitations"})
    fields(data["requested_universe"], {"market_cap", "spot_volume"}, {"candidate_packet"})
    now = epoch(as_of or stamp(run.clock()))
    total_cap = 1100 if run.intake["depth"] == "deep" else 600
    caps = {"market_cap": total_cap-100, "spot_volume": 100, "candidate_packet": total_cap}
    requested = {k: integer(data["requested_universe"].get(k, 0), 0, cap) for k, cap in caps.items()}
    need(0 < sum(requested.values()) <= total_cap, "empty or oversized universe")
    constraints = run.intake["constraints"]
    thresholds = {**SCREEN_DEFAULTS, **constraints.get("screen_thresholds", {})}
    fields(thresholds, set(SCREEN_DEFAULTS)); integer(thresholds["history_days"], 1, 3650)
    for k in ("spot_volume_usd", "pair_volume_usd"): need(number(thresholds[k]) > 0, "positive screening threshold required")
    includes = constraints.get("include_categories", [])
    categories = {"crypto", "stablecoin", "leveraged", "tokenized_noncrypto", "wrapped"}
    need(isinstance(includes, list) and set(includes) <= categories, "invalid category override")
    for key in ("exchange_filter", "sector_filter"):
        need(constraints[key] is None or isinstance(constraints[key], str) and constraints[key].strip(), "invalid screen filter")
    need(isinstance(constraints["exclusions"], list) and all(isinstance(v, str) for v in constraints["exclusions"]), "invalid exclusions")

    pages, seen, population = [], [], {}
    offsets = {k: 0 for k in caps}; exhausted = set(); partial = False
    for page in array(data["pages"]):
        fields(page, {"source_id", "basis", "offset", "limit", "evidence_id"})
        source, basis = text(page["source_id"]), page["basis"]
        need(basis in caps and basis not in exhausted, "invalid page basis or page after exhaustion")
        offset, limit = integer(page["offset"]), integer(page["limit"], 1, 250)
        need(offset == offsets[basis] and offset + limit <= requested[basis], "page overlap, hole or out-of-scope page")
        offsets[basis] += limit
        row = refs([page["evidence_id"]], ev.rows)[0]
        assets, status = [], "unavailable"
        if row["availability"] == "observed":
            md = row["metadata"]
            need(md.get("kind") == "universe_page" and all(md.get(k) == page[k] for k in ("source_id", "basis", "offset", "limit")), "page metadata mismatch")
            need(any(c["source_id"] == source for c in ev.sources([row["id"]])), "page source mismatch")
            assets = md["asset_ids"]; refs(assets, ev.assets, False)
            need(len(assets) <= limit and set(assets) == set(row["asset_ids"]), "page asset count mismatch")
            need(md.get("observed_at") and 0 <= now - epoch(md["observed_at"]) <= 86400, "stale universe page")
            need(type(md.get("exhausted")) is bool and md["exhausted"] == (len(assets) < limit), "page exhaustion mismatch")
            if md["exhausted"]: exhausted.add(basis)
            if not assets and offset == 0: partial = True
            status = "received"
            seen.extend(a for a in assets if a not in seen)
        else:
            partial = True
        key = source + ":" + basis
        counts = population.setdefault(key, {"source_id": source, "basis": basis, "pages_requested": 0, "pages_received": 0, "rows_received": 0})
        counts["pages_requested"] += 1; counts["pages_received"] += status == "received"; counts["rows_received"] += len(assets)
        pages.append({**page, "status": status, "asset_ids": assets})
    if any(offsets[k] < requested[k] and k not in exhausted for k in caps): partial = True

    aliases = {}
    for d in array(data["deduplications"]):
        fields(d, {"asset_id", "canonical_asset_id", "kind", "evidence_ids"})
        a, canonical = d["asset_id"], d["canonical_asset_id"]
        need(a in seen and canonical in seen and a != canonical and a not in aliases and d["kind"] in {"same_asset", "wrapped_exposure"}, "invalid deduplication")
        rows = refs(d["evidence_ids"], ev.rows)
        need(any(e["availability"] == "observed" and {a, canonical} <= set(e["asset_ids"]) for e in rows), "deduplication needs verified cross-identity evidence")
        aliases[a] = d
    need(not any(d["canonical_asset_id"] in aliases for d in aliases.values()), "chained/cyclic deduplication")
    facts = {}
    for fact in array(data["facts"]):
        fields(fact, {"asset_id", "facts_evidence_id", "lead_evidence_ids", "book_evidence_ids", "concentration_evidence_id"})
        aid = fact["asset_id"]; need(aid in seen and aid not in facts, "unknown or repeated screen fact")
        facts[aid] = fact
    candidates = []
    for aid in seen:
        reasons, evidence_ids, leads, quality_reasons, matching = [], [], [], [], []
        eligibility, quality = "eligible", False
        def exclude(reason):
            nonlocal eligibility
            eligibility = "excluded"; reasons.append(reason)
        def unknown(reason):
            nonlocal eligibility
            if eligibility != "excluded": eligibility = "unknown"
            reasons.append(reason)
        duplicate = aliases.get(aid)
        if duplicate and (duplicate["kind"] == "same_asset" or "wrapped" not in includes):
            exclude("duplicate_" + duplicate["kind"]); evidence_ids.extend(duplicate["evidence_ids"])
        if aid in constraints["exclusions"]: exclude("user_exclusion")
        fact = facts.get(aid)
        if fact is None:
            unknown("screen_facts_missing")
        else:
            row = refs([fact["facts_evidence_id"]], ev.rows)[0]; evidence_ids.append(row["id"])
            need(aid in row["asset_ids"], "screen fact asset mismatch")
            if row["availability"] != "observed":
                unknown("screen_facts_unavailable")
            else:
                md = row["metadata"]
                fields(md, {"kind", "category", "sector", "history_days", "volume_scope", "spot_volume_usd", "pair_volume_usd", "material_instrument_id", "active_spot_instrument_ids", "observed_at"})
                need(md["kind"] == "screen_facts" and md["category"] in categories | {None}
                     and md["volume_scope"] in {"spot", "aggregate_unknown", "derivatives"}, "invalid screen facts")
                if md["category"] is None: unknown("category_unknown")
                elif md["category"] in {"stablecoin", "leveraged", "tokenized_noncrypto"} - set(includes): exclude("excluded_category_" + md["category"])
                if constraints["sector_filter"]:
                    if md["sector"] is None: unknown("sector_unknown")
                    elif md["sector"].casefold() != constraints["sector_filter"].casefold(): exclude("sector_filter")
                if md["history_days"] is None: unknown("history_unknown")
                elif integer(md["history_days"], 0, 100000) < thresholds["history_days"]: exclude("short_history_watch_only")
                if md["observed_at"] is None or not 0 <= now - epoch(md["observed_at"]) <= 86400: unknown("stale_screen_facts")
                status_known = md["active_spot_instrument_ids"] is not None
                if not status_known: unknown("active_spot_status_unknown")
                instruments = refs(md["active_spot_instrument_ids"] if status_known else [], ev.instruments, False)
                for inst in instruments:
                    need(inst["asset_id"] == aid and inst["market_type"] == "spot" and inst["status"] in {"active", "online"}, "unverified active spot instrument")
                    need(any(e["availability"] == "observed" for e in refs(inst["status_evidence_ids"], ev.rows)), "missing market status evidence")
                matching = [i for i in instruments if constraints["exchange_filter"] is None or i["venue"].casefold() == constraints["exchange_filter"].casefold()]
                if status_known and not matching: exclude("no_confirmed_active_spot_market" if not instruments else "exchange_filter")
                if md["volume_scope"] != "spot": unknown("spot_volume_unverified")
                for field, threshold in (("spot_volume_usd", "spot_volume_usd"), ("pair_volume_usd", "pair_volume_usd")):
                    if md[field] is None: unknown(field + "_unknown")
                    elif md["volume_scope"] == "spot" and number(md[field]) < number(thresholds[threshold]): exclude(field + "_below_threshold")
                if md["pair_volume_usd"] is not None:
                    need(md["material_instrument_id"] in [i["id"] for i in instruments], "pair turnover lacks active instrument")
                    if md["spot_volume_usd"] is not None: need(number(md["pair_volume_usd"]) <= number(md["spot_volume_usd"]), "pair turnover exceeds total")
                    if constraints["exchange_filter"] and md["material_instrument_id"] not in [i["id"] for i in matching]: unknown("filtered_pair_volume_unverified")
            for lead in refs(fact["lead_evidence_ids"], ev.rows, False):
                need(aid in lead["asset_ids"], "lead asset mismatch"); evidence_ids.append(lead["id"])
                if lead["availability"] != "observed": continue
                lm = lead["metadata"]; need(lm.get("kind") == "screen_lead", "typed lead required")
                basis = lm.get("basis")
                if basis == "relative_strength":
                    fields(lm, {"kind", "basis", "window_start", "window_end", "asset_return", "benchmark_return", "quote", "benchmark_asset_id"})
                    need(lm["benchmark_asset_id"] in ev.assets and lm["benchmark_asset_id"] != aid, "lead benchmark required")
                    need(epoch(lm["window_start"]) < epoch(lm["window_end"]) and 0 <= now-epoch(lm["window_end"]) <= 86400, "stale/invalid lead window")
                    text(lm["quote"])
                    if number(lm["asset_return"]) > number(lm["benchmark_return"]) > -100: leads.append(basis)
                elif basis == "volume_change":
                    fields(lm, {"kind", "basis", "current_start", "current_end", "baseline_start", "baseline_end", "current_volume_usd", "baseline_volume_usd", "scope"})
                    duration = epoch(lm["current_end"])-epoch(lm["current_start"])
                    need(duration > 0 and duration == epoch(lm["baseline_end"])-epoch(lm["baseline_start"]) and epoch(lm["baseline_end"]) <= epoch(lm["current_start"]) and 0 <= now-epoch(lm["current_end"]) <= 86400 and lm["scope"] == "spot", "volume lead needs comparable observed spot baseline")
                    if number(lm["current_volume_usd"]) > number(lm["baseline_volume_usd"]) > 0: leads.append(basis)
                elif basis == "catalyst":
                    fields(lm, {"kind", "basis", "event_at", "checked_at", "status"})
                    need(epoch(run.intake["received_at"]) <= epoch(lm["checked_at"]) <= now, "catalyst lead not rechecked")
                    if lm["status"] == "scheduled" and now <= epoch(lm["event_at"]) <= now+90*86400: leads.append(basis)
                else: raise Invalid("unsupported lead basis")
            books = refs(fact["book_evidence_ids"], ev.rows, False)
            for book in books:
                need(aid in book["asset_ids"], "quality book asset mismatch")
                if book["availability"] != "observed": continue
                bm = book["metadata"]; need(bm.get("kind") == "book", "quality needs an actual book")
                inst = ev.instruments[book["instrument_id"]]
                if inst["id"] not in [i["id"] for i in matching]: continue
                if bm["observed_at"] and 0 <= now-epoch(bm["observed_at"]) <= 900 and book_calculations(book)["depth_scope"] == "complete_band":
                    quality = True; evidence_ids.append(book["id"])
            if not quality: quality_reasons.append("fresh_spread_and_full_depth_band_unverified")
            concentration = fact["concentration_evidence_id"]
            if concentration:
                row = refs([concentration], ev.rows)[0]; need(aid in row["asset_ids"], "concentration asset mismatch")
                cm = row["metadata"]
                if row["availability"] == "observed":
                    need(cm.get("kind") == "market_concentration" and 0 <= number(cm["largest_venue_share"]) <= 1 and cm["scope"] == "spot", "invalid concentration")
                    if cm.get("observed_at") and 0 <= now-epoch(cm["observed_at"]) <= 86400: evidence_ids.append(row["id"])
                    else: quality_reasons.append("concentration_stale")
                else: quality_reasons.append("concentration_unavailable")
            else: quality_reasons.append("concentration_unknown")
        if not fact: quality_reasons.append("market_quality_unexamined")
        candidates.append({"asset_id": aid, "eligibility": eligibility, "reasons": reasons or ["screen_thresholds_met"],
                           "evidence_ids": list(dict.fromkeys(evidence_ids)), "leads": list(dict.fromkeys(leads)),
                           "quality_verified": quality and not quality_reasons, "quality_gaps": quality_reasons,
                           "review_stage": "screened" if fact or eligibility == "excluded" else "unexamined", "disposition": "rejected" if eligibility == "excluded" and "short_history_watch_only" not in reasons else "watch_only"})
    order = array(data["lead_order"])
    need(len(order) == len(set(order)) and set(order) <= set(seen), "invalid lead order")
    by_id = {c["asset_id"]: c for c in candidates}
    eligible_leads = {c["asset_id"] for c in candidates if c["eligibility"] == "eligible" and c["leads"]}
    need(set(order) == eligible_leads, "lead order must retain every eligible lead before bounded selection")
    selected = order[:20 if run.intake["depth"] == "deep" else 10]
    for aid in selected: by_id[aid]["review_stage"] = "selected_for_research"
    if any(c["eligibility"] == "unknown" or c["review_stage"] == "unexamined" for c in candidates): partial = True
    for limitation in array(data["limitations"]): text(limitation)
    return {"version": SCREEN_VERSION, "input": data, "as_of": stamp(now), "requested_universe": requested,
            "source_ids": list(dict.fromkeys(p["source_id"] for p in pages)), "source_population": list(population.values()),
            "filters": {**{k: constraints[k] for k in ("exchange_filter", "sector_filter", "exclusions")}, "include_categories": includes}, "thresholds": thresholds,
            "pages": pages, "pages_requested": len(pages), "pages_received": sum(p["status"] == "received" for p in pages),
            "unique_assets_seen": len(seen), "deduplicated_assets": len(seen)-sum(any(reason.startswith("duplicate_") for reason in c["reasons"]) for c in candidates),
            "candidates": candidates, "shortlisted_ids": selected, "status": "partial" if partial else "complete_within_scope",
            "limitations": data["limitations"]}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("init", "fetch", "inspect", "resolve", "calculate", "handoff", "screen"))
    p.add_argument("input", nargs="?", help="JSON file or - for stdin")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--allow-network", action="store_true")
    p.add_argument("--as-of")
    args = p.parse_args(argv)
    try:
        data = decode(sys.stdin.buffer.read(MAX_RESPONSE+1)) if args.input == "-" else read_file(args.input) if args.input else None
        if args.action == "init":
            result = init_run(args.run, data)
        else:
            with Run(args.run) as run:
                if args.action == "fetch":
                    result = fetch(run, data, args.allow_network)
                elif args.action == "inspect":
                    result = inspect_run(run, args.as_of)
                elif args.action == "resolve":
                    need(isinstance(data, dict) and set(data) <= {"query", "provider_id", "chain", "address"}, "invalid resolve input")
                    result = resolve_asset(candidates=run.evidence["assets"], **data)
                elif args.action == "screen":
                    if args.as_of: need(run.intake["constraints"].get("synthetic") is True, "screen clock override is fixture-only")
                    result = screening(run, data, args.as_of)
                    atomic(run.root, "screen.json", result)
                elif args.action == "handoff":
                    need(isinstance(data, dict), "handoff input required")
                    result = handoff(run, {**data, "allow_network": args.allow_network})
                else:
                    result = calculate(run, data)
        print(encoded(redact(result)).decode(), end="")
        return 2 if result.get("status") in ("partial", "unresolved", "ambiguous", "candidate") else 0
    except (Invalid, OSError, KeyError, TypeError, ValueError, OverflowError):
        # No exception repr, user input, URLs or private paths are emitted.
        print(json.dumps({"status": "error", "reason_code": "invalid_input_or_state"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
