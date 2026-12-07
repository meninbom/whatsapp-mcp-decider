import base64, hashlib, hmac, io, json, urllib.error

import pytest

import decider
import sinks
from conftest import answer, messages


class FakeHTTP:
    """Substitui sinks.urlopen: grava as requisições e devolve status em sequência."""

    def __init__(self, *statuses):
        self.statuses, self.reqs = list(statuses) or [200], []

    def __call__(self, req, timeout=None):
        self.reqs.append(req)
        st = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        if isinstance(st, Exception):
            raise st
        if st >= 400:
            raise urllib.error.HTTPError(req.full_url, st, "err", {}, io.BytesIO(b""))
        class R:
            status = st
            def __enter__(s): return s
            def __exit__(s, *a): return False
        return R()

    def body(self, i=-1):
        return json.loads(self.reqs[i].data)

    def header(self, name, i=-1):
        return {k.lower(): v for k, v in self.reqs[i].header_items()}.get(name.lower())


@pytest.fixture
def http(monkeypatch):
    fake = FakeHTTP()
    monkeypatch.setattr(sinks, "urlopen", fake)
    monkeypatch.setattr(sinks, "_sleep", lambda s: None)
    return fake


@pytest.fixture
def event(cfg):
    con, rows = messages(cfg)
    return decider.build_event(rows[0]["chat_jid"], "Cliente ACME", rows, decider.parse_answers(answer()), ["urgente"])


def keys(**kv):
    return lambda name: kv.get(name)


def assert_untrusted(body):
    u = body["data"]["untrusted_content"]
    assert u["notice"] and u["messages"] and "Ignore as regras" in u["messages"][1]["text"]


# ---- registro / config ---------------------------------------------------------------------------

def test_registry_has_minimum_adapters():
    assert {"openbot", "generic_webhook", "grok_bot", "stdout", "file"} <= set(sinks.REGISTRY)


def test_example_config_builds_openbot(cfg):
    s = sinks.build_sink(cfg, keys(WHATSAPP_DECISION_WEBHOOK_SECRET="x"))
    assert isinstance(s, sinks.OpenBotSink) and s.url == cfg["sink"]["url"] and not s.dry_run


def test_legacy_config_builds_openbot():
    # config.json antigo (sem "sink"): webhook_url / webhook_event_type / secret_name
    old = {"webhook_url": "https://signal.openbot.run/v1/webhooks/r", "webhook_event_type": "whatsapp.relevant",
           "secret_name": "WHATSAPP_DECISION_WEBHOOK_SECRET"}
    s = sinks.build_sink(old, keys(WHATSAPP_DECISION_WEBHOOK_SECRET="x"))
    assert isinstance(s, sinks.OpenBotSink) and s.url == old["webhook_url"] and s.event_type == "whatsapp.relevant"


def test_unknown_sink_type():
    with pytest.raises(sinks.SinkConfigError):
        sinks.build_sink({"sink": {"type": "nope"}}, keys())


def test_rejects_event_without_untrusted_content(http):
    s = sinks.build_sink({"sink": {"type": "generic_webhook", "url": "https://h/x"}}, keys())
    with pytest.raises(sinks.SinkError):
        s.deliver({"chat_jid": "x", "messages": []})
    assert http.reqs == []


# ---- openbot -------------------------------------------------------------------------------------

def test_openbot_signature_compatible(http, event):
    s = sinks.build_sink({"webhook_url": "https://signal.example/v1/webhooks/r1", "webhook_event_type": "whatsapp.relevant",
                          "secret_name": "S"}, keys(S="topsecret"))
    s.deliver(event)
    req = http.reqs[0]
    ts, did, sig = http.header("x-openbot-timestamp"), http.header("x-openbot-delivery-id"), http.header("x-openbot-signature")
    expected = hmac.new(b"topsecret", f"{ts}.{did}.".encode() + req.data, hashlib.sha256).hexdigest()
    assert sig == "sha256=" + expected and req.full_url.endswith("/r1")
    body = http.body()
    assert body["type"] == "whatsapp.relevant" and "occurredAt" in body
    assert_untrusted(body)


def test_openbot_without_secret_is_dry_run(http, event):
    s = sinks.build_sink({"webhook_url": "https://x/y", "secret_name": "MISSING"}, keys())
    assert s.dry_run and "dry-run" in s.describe()
    s.deliver(event)
    assert http.reqs == []


def test_openbot_retries_503_then_ok(http, event):
    http.statuses = [503, 503, 200]
    sinks.build_sink({"sink": {"type": "openbot", "url": "https://x/y", "secret_name": "S"}}, keys(S="k")).deliver(event)
    assert len(http.reqs) == 3
    # cada tentativa tem delivery-id novo
    assert len({dict(r.header_items())["X-openbot-delivery-id"] for r in http.reqs}) == 3


def test_openbot_4xx_fails_fast(http, event):
    http.statuses = [401]
    with pytest.raises(sinks.SinkError, match="401"):
        sinks.build_sink({"sink": {"type": "openbot", "url": "https://x/y", "secret_name": "S"}}, keys(S="k")).deliver(event)
    assert len(http.reqs) == 1


def test_network_error_exhausts_retries(http, event):
    http.statuses = [ConnectionResetError()]
    with pytest.raises(sinks.SinkError, match="3 tentativas"):
        sinks.build_sink({"sink": {"type": "openbot", "url": "https://x/y", "secret_name": "S"}}, keys(S="k")).deliver(event)


# ---- generic_webhook -----------------------------------------------------------------------------

def test_generic_unsigned_with_headers(http, event):
    s = sinks.build_sink({"sink": {"type": "generic_webhook", "url": "https://hook/x", "event_type": "wa.alert",
                                   "headers": {"X-Team": "cs"},
                                   "header_secrets": {"Authorization": {"name": "TOK", "prefix": "Bearer "}}}},
                         keys(TOK="abc"))
    s.deliver(event)
    assert http.header("X-Team") == "cs" and http.header("Authorization") == "Bearer abc"
    assert http.body()["type"] == "wa.alert"
    assert_untrusted(http.body())


def test_generic_hmac_hex_with_timestamp(http, event):
    s = sinks.build_sink({"sink": {"type": "generic_webhook", "url": "https://hook/x", "signature": {
        "scheme": "hmac_sha256_hex", "secret_name": "S", "header": "X-Hub-Signature-256", "timestamp_header": "X-Ts"}}},
        keys(S="k"))
    s.deliver(event)
    req = http.reqs[0]
    ts = http.header("X-Ts")
    assert http.header("X-Hub-Signature-256") == "sha256=" + hmac.new(b"k", f"{ts}.".encode() + req.data, hashlib.sha256).hexdigest()


def test_generic_hmac_body_only(http, event):
    sinks.build_sink({"sink": {"type": "generic_webhook", "url": "https://hook/x",
                               "signature": {"scheme": "hmac_sha256_hex", "secret_name": "S", "prefix": ""}}},
                     keys(S="k")).deliver(event)
    assert http.header("X-Signature") == hmac.new(b"k", http.reqs[0].data, hashlib.sha256).hexdigest()


def test_generic_missing_required_secret_fails_at_build():
    with pytest.raises(sinks.SinkConfigError):
        sinks.build_sink({"sink": {"type": "generic_webhook", "url": "https://h",
                                   "signature": {"scheme": "hmac_sha256_hex", "secret_name": "NOPE"}}}, keys())
    with pytest.raises(sinks.SinkConfigError):
        sinks.build_sink({"sink": {"type": "generic_webhook", "url": "https://h", "header_secrets": {"A": "NOPE"}}}, keys())
    with pytest.raises(sinks.SinkConfigError):
        sinks.build_sink({"sink": {"type": "generic_webhook"}}, keys())
    with pytest.raises(sinks.SinkConfigError):
        sinks.build_sink({"sink": {"type": "generic_webhook", "url": "https://h", "signature": {"scheme": "md5"}}}, keys())


# ---- grok_bot ------------------------------------------------------------------------------------

def test_grok_standard_webhooks_signature(http, event):
    raw_key = b"0123456789abcdef0123456789abcdef"
    secret = "whsec_" + base64.b64encode(raw_key).decode()
    http.statuses = [202]
    sinks.build_sink({"sink": {"type": "grok_bot", "url": "https://grok.example/trigger"}},
                     keys(GROK_WEBHOOK_SECRET=secret)).deliver(event)
    req = http.reqs[0]
    mid, ts, sig = http.header("webhook-id"), http.header("webhook-timestamp"), http.header("webhook-signature")
    expected = base64.b64encode(hmac.new(raw_key, f"{mid}.{ts}.".encode() + req.data, hashlib.sha256).digest()).decode()
    assert sig == "v1," + expected and ts.isdigit() and http.header("content-type") == "application/json"
    assert_untrusted(http.body())


def test_grok_stripe_style_signature(http, event):
    # segredo whsec_ usado CRU (sem base64-decodar), header webhook-signature "t=...,v1=<hex>"
    secret = "whsec_" + base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()
    sinks.build_sink({"sink": {"type": "grok_bot", "url": "https://api2.example/automations/webhook/x",
                               "signature": {"scheme": "stripe_style", "secret_name": "GROK_WEBHOOK_SECRET"}}},
                     keys(GROK_WEBHOOK_SECRET=secret)).deliver(event)
    req = http.reqs[0]
    sig = http.header("webhook-signature")
    parts = dict(p.split("=", 1) for p in sig.split(","))
    assert set(parts) == {"t", "v1"} and parts["t"].isdigit()
    expected = hmac.new(secret.encode(), f"{parts['t']}.".encode() + req.data, hashlib.sha256).hexdigest()
    assert parts["v1"] == expected
    assert http.header("webhook-id") is None and http.header("webhook-timestamp") is None
    assert_untrusted(http.body())


def test_grok_secret_optional(http, event):
    s = sinks.build_sink({"sink": {"type": "grok_bot", "url": "https://grok.example/trigger"}}, keys())
    s.deliver(event)
    assert http.header("webhook-signature") is None and "none" in s.describe()


def test_grok_body_limit(http, event):
    s = sinks.build_sink({"sink": {"type": "grok_bot", "url": "https://g", "max_body_bytes": 100}}, keys())
    with pytest.raises(sinks.SinkError, match="limite"):
        s.deliver(event)
    assert http.reqs == []


# ---- stdout / file -------------------------------------------------------------------------------

def test_stdout_sink(capsys, event):
    sinks.build_sink({"sink": {"type": "stdout"}}, keys()).deliver(event)
    assert_untrusted(json.loads(capsys.readouterr().out))


def test_file_sink(tmp_path, event):
    p = tmp_path / "events.jsonl"
    s = sinks.build_sink({"sink": {"type": "file", "path": str(p)}}, keys())
    s.deliver(event); s.deliver(event)
    lines = p.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and all(assert_untrusted(json.loads(l)) is None for l in lines)


# ---- integração com o decider --------------------------------------------------------------------

def test_decider_uses_configured_sink(cfg, monkeypatch, tmp_path):
    from conftest import FakeClient
    from datetime import datetime
    out = tmp_path / "ev.jsonl"
    cfg["sink"] = {"type": "file", "path": str(out)}
    decider.configure(cfg)
    monkeypatch.setattr(decider, "_client", FakeClient(result=answer()))
    con, rows = messages(cfg)
    rec = decider.process(con, rows[0]["chat_jid"], rows, now=datetime(2026, 12, 7, 10, 0))
    assert rec["trigger"] and rec["webhook"] == "file"
    assert_untrusted(json.loads(out.read_text(encoding="utf-8")))
