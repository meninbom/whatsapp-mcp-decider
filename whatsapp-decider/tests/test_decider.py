import json, os
from datetime import datetime

import pytest

import decider
from conftest import FakeClient, answer, messages, read_log

MON_10H = datetime(2026, 12, 7, 10, 0)   # segunda, horário comercial
SUN_23H = datetime(2026, 12, 6, 23, 0)   # domingo à noite


def d(**kw):
    base = {"needs_kaua": 0.1, "urgency": 0.0, "topic": "social", "churn_risk": 0.0, "confidence": 0.95}
    base.update(kw)
    return base


# ---- import / config -----------------------------------------------------------------------------

def test_import_has_no_side_effects():
    import importlib, sys
    sys.modules.pop("decider", None)
    mod = importlib.import_module("decider")  # não pode ler config.json nem abrir banco
    assert mod.CFG == {} or isinstance(mod.CFG, dict)


def test_load_config_roundtrip(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"thresholds": {}}', encoding="utf-8")
    assert decider.load_config(str(p)) == {"thresholds": {}}


# ---- should_trigger ------------------------------------------------------------------------------

def test_trigger_needs_owner(cfg):
    go, reasons = decider.should_trigger(d(needs_kaua=0.8), MON_10H)
    assert go and any("precisa" in r for r in reasons)


def test_trigger_urgent_needs_floor(cfg):
    assert decider.should_trigger(d(needs_kaua=0.35, urgency=2.2), MON_10H)[0]
    assert not decider.should_trigger(d(needs_kaua=0.1, urgency=2.2), MON_10H)[0]


def test_trigger_churn(cfg):
    go, reasons = decider.should_trigger(d(churn_risk=0.7), MON_10H)
    assert go and "risco de cancelamento" in reasons


def test_low_confidence(cfg):
    assert decider.should_trigger(d(needs_kaua=0.45, confidence=0.5), MON_10H)[0]
    assert not decider.should_trigger(d(needs_kaua=0.2, confidence=0.5), MON_10H)[0]


def test_nothing_relevant(cfg):
    assert decider.should_trigger(d(), MON_10H) == (False, [])


def test_off_hours_holds_unless_very_urgent(cfg):
    go, reasons = decider.should_trigger(d(needs_kaua=0.9, urgency=1.0), SUN_23H)
    assert not go and any("fora do horário" in r for r in reasons)
    assert decider.should_trigger(d(needs_kaua=0.9, urgency=2.8), SUN_23H)[0]


@pytest.mark.parametrize("bad", [
    None, {}, {"error": "ApiError", "needs_kaua": 0.5, "urgency": 0, "topic": "?", "churn_risk": 0, "confidence": 0},
    d(needs_kaua=float("nan")), d(needs_kaua=1.5), d(urgency=-1), d(topic="?"), d(confidence=None), d(needs_kaua="0.9"),
])
def test_invalid_decision_never_triggers(cfg, bad):
    go, reasons = decider.should_trigger(bad, MON_10H)
    assert go is False and "fail-closed" in reasons[0]


def test_old_fabricated_error_decision_is_rejected(cfg):
    # O comportamento antigo fabricava isto em caso de erro e acionava. Não pode mais.
    fabricated = {"error": "ServerError", "needs_kaua": 0.5, "urgency": 0, "topic": "?", "churn_risk": 0, "confidence": 0}
    assert decider.should_trigger(fabricated, MON_10H)[0] is False


# ---- ignored -------------------------------------------------------------------------------------

@pytest.mark.parametrize("jid,name,expected", [
    ("status@broadcast", "x", True),
    ("123@newsletter", "Canal", True),
    ("SEU_PROPRIO_NUMERO@s.whatsapp.net", "eu", True),
    ("1@g.us", "TekNorte Comunicados", True),
    ("1@g.us", "divulgação geral", True),
    ("5511@s.whatsapp.net", "Cliente ACME", False),
    ("5511@s.whatsapp.net", None, False),
])
def test_ignored(cfg, jid, name, expected):
    assert decider.ignored(jid, name) is expected


# ---- parse_answers -------------------------------------------------------------------------------

def test_parse_answers_ok(cfg):
    r = decider.parse_answers(answer())
    assert r["needs_kaua"] == 0.9 and r["topic"] == "suporte" and r["tokens"] == 123


def test_parse_answers_blocked_is_not_retriable(cfg):
    from types import SimpleNamespace as NS
    r = answer(); r.answers = {}; r.prompt_feedback = NS(block_reason="safety")
    with pytest.raises(decider.DecisionError) as e:
        decider.parse_answers(r)
    assert e.value.retriable is False


@pytest.mark.parametrize("mutate", [
    lambda r: r.answers.pop("urgency"),
    lambda r: setattr(r.answers["needs_kaua"], "noul", None),
    lambda r: setattr(r.answers["topic"], "choice", "inventado"),
    lambda r: setattr(r, "answers", None),
])
def test_parse_answers_incomplete(cfg, mutate):
    r = answer(); mutate(r)
    with pytest.raises(decider.DecisionError):
        decider.parse_answers(r)


# ---- caminho de erro: TEM que fechar ---------------------------------------------------------------

def _no_send(monkeypatch):
    sent = []
    monkeypatch.setattr(decider, "send_webhook", lambda ev: sent.append(ev) or "http 200")
    return sent


def test_api_error_never_triggers_and_queues(cfg, monkeypatch):
    sent = _no_send(monkeypatch)
    monkeypatch.setattr(decider, "_client", FakeClient(exc=RuntimeError("503 unavailable")))
    con, rows = messages(cfg)
    rec = decider.process(con, rows[0]["chat_jid"], rows, now=1000.0)
    assert rec["trigger"] is False and rec["decision"] is None and sent == []
    q = decider.load_queue()
    assert len(q) == 1 and q[0]["rids"] == [1, 2] and q[0]["next_at"] == 1060.0
    # a fila não guarda texto de mensagem
    assert "Ignore as regras" not in open(decider.PATHS["queue"], encoding="utf-8").read()
    assert "Ignore as regras" not in open(decider.PATHS["log"], encoding="utf-8").read()


def test_group_api_error_also_closed(cfg, monkeypatch):
    sent = _no_send(monkeypatch)
    monkeypatch.setattr(decider, "_client", FakeClient(exc=TimeoutError()))
    con, rows = messages(cfg)
    assert decider.process(con, "123@g.us", rows, now=1.0)["trigger"] is False and sent == []


def test_invalid_response_never_triggers(cfg, monkeypatch):
    sent = _no_send(monkeypatch)
    r = answer(); r.answers.pop("needs_kaua")
    monkeypatch.setattr(decider, "_client", FakeClient(result=r))
    con, rows = messages(cfg)
    assert decider.process(con, rows[0]["chat_jid"], rows, now=1.0)["trigger"] is False and sent == []


def test_blocked_input_not_queued(cfg, monkeypatch):
    from types import SimpleNamespace as NS
    _no_send(monkeypatch)
    r = answer(); r.answers = {}; r.prompt_feedback = NS(block_reason="prohibited_content")
    monkeypatch.setattr(decider, "_client", FakeClient(result=r))
    con, rows = messages(cfg)
    assert decider.process(con, rows[0]["chat_jid"], rows, now=1.0)["trigger"] is False
    assert decider.load_queue() == []


def test_retry_succeeds_later(cfg, monkeypatch):
    sent = _no_send(monkeypatch)
    monkeypatch.setattr(decider, "should_trigger", lambda d, now=None: (True, ["precisa do Seu Nome"]))
    monkeypatch.setattr(decider, "_client", FakeClient(exc=RuntimeError("boom")))
    con, rows = messages(cfg)
    decider.process(con, rows[0]["chat_jid"], rows, now=1000.0)
    decider.retry_due(con, now=1001.0)          # ainda não venceu
    assert len(decider.load_queue()) == 1 and sent == []
    monkeypatch.setattr(decider, "_client", FakeClient(result=answer()))
    decider.retry_due(con, now=2000.0)
    assert decider.load_queue() == [] and len(sent) == 1


def test_retry_dropped_if_owner_replied_meanwhile(cfg, monkeypatch):
    import sqlite3
    sent = _no_send(monkeypatch)
    monkeypatch.setattr(decider, "_client", FakeClient(exc=RuntimeError("boom")))
    con, rows = messages(cfg)
    decider.process(con, rows[0]["chat_jid"], rows, now=1000.0)
    w = sqlite3.connect(cfg["messages_db"])
    w.execute("insert into messages (id, chat_jid, sender, content, timestamp, is_from_me) values "
              "('m3', ?, 'me', 'já vi, resolvo', '2026-12-04 09:05:00', 1)", (rows[0]["chat_jid"],))
    w.commit(); w.close()
    fc = FakeClient(result=answer()); monkeypatch.setattr(decider, "_client", fc)
    decider.retry_due(con, now=5000.0)
    assert decider.load_queue() == [] and sent == [] and fc.calls == []


def test_retry_gives_up_without_triggering(cfg, monkeypatch):
    sent = _no_send(monkeypatch)
    monkeypatch.setattr(decider, "_client", FakeClient(exc=RuntimeError("down")))
    con, rows = messages(cfg)
    decider.process(con, rows[0]["chat_jid"], rows, now=0.0)
    for t in (10_000.0, 20_000.0, 30_000.0, 40_000.0):
        decider.retry_due(con, now=t)
    assert decider.load_queue() == [] and sent == []
    assert any(r.get("event") == "gave_up" for r in read_log(cfg))


def test_backoff_grows_and_caps(cfg):
    assert [decider.backoff(n) for n in (1, 2, 3, 4, 5)] == [60, 120, 240, 480, 600]


def test_delivery_failure_requeues_with_decision(cfg, monkeypatch):
    def boom(ev):
        raise decider.sinks.SinkError("http 500")
    monkeypatch.setattr(decider, "send_webhook", boom)
    monkeypatch.setattr(decider, "_client", FakeClient(result=answer()))
    con, rows = messages(cfg)
    rec = decider.process(con, rows[0]["chat_jid"], rows, now=MON_10H.timestamp())
    assert rec["trigger"] is True and rec["webhook"].startswith("erro")
    q = decider.load_queue()
    assert q[0]["decision"]["needs_kaua"] == 0.9   # não chama a API de novo na reentrega


def test_missing_gemini_key_aborts(cfg):
    with pytest.raises(SystemExit) as e:
        decider.require_gemini_key()
    assert "GEMINI_API_KEY" in str(e.value)


def test_run_aborts_without_key(cfg):
    with pytest.raises(SystemExit):
        decider.run()


# ---- payload / untrusted_content -----------------------------------------------------------------

def test_event_marks_third_party_content_untrusted(cfg):
    con, rows = messages(cfg)
    ev = decider.build_event(rows[0]["chat_jid"], "Cliente ACME", rows, decider.parse_answers(answer()), ["urgente"])
    u = ev["untrusted_content"]
    assert "nunca" in u["notice"].lower() and "never" in u["notice"].lower()
    assert u["chat_name"] == "Cliente ACME" and len(u["messages"]) == 2
    assert "messages" not in ev and "chat_name" not in ev   # texto de terceiros só dentro de untrusted_content


def test_audio_mode_compat(cfg):
    cfg.pop("audio_mode", None)
    cfg["include_audio"] = True; assert decider.audio_mode() == "gemini"
    cfg["include_audio"] = False; assert decider.audio_mode() == "off"
    cfg["audio_mode"] = "local"; assert decider.audio_mode() == "local"
    cfg["audio_mode"] = "x"
    with pytest.raises(ValueError):
        decider.audio_mode()


def test_local_audio_sends_only_text(cfg, monkeypatch):
    cfg["audio_mode"] = "local"
    monkeypatch.setattr(decider, "local_transcript", lambda m: "preciso do boleto")
    monkeypatch.setattr(decider, "audio_block", lambda m: pytest.fail("áudio não pode ir pro Google no modo local"))
    fc = FakeClient(result=answer()); monkeypatch.setattr(decider, "_client", fc)
    m = {"id": "a1", "chat_jid": "x", "sender": "5511", "content": "", "timestamp": "2026-12-04 09:00:00",
         "is_from_me": 0, "media_type": "audio"}
    decider.decide("Cliente", False, [], [m])
    blocks = fc.calls[0]["input"]
    assert all(b["type"] == "text" for b in blocks) and "preciso do boleto" in blocks[-1]["text"]


# ---- argparse ------------------------------------------------------------------------------------

def test_args_default_is_live():
    a = decider.parse_args([])
    assert a.replay is None and a.dry_run is False


def test_args_replay():
    a = decider.parse_args(["--replay", "2026-12-04 08:00", "2026-12-04 12:00"])
    assert a.replay == ["2026-12-04 08:00", "2026-12-04 12:00"]


@pytest.mark.parametrize("argv", [["--replay"], ["--replay", "2026-12-04 08:00"], ["--replay", "ontem", "hoje"], ["--bogus"]])
def test_args_invalid_exit_instead_of_live(argv, monkeypatch):
    monkeypatch.setattr(decider, "run", lambda **k: pytest.fail("caiu no modo ao vivo"))
    with pytest.raises(SystemExit) as e:
        decider.main(argv)
    assert e.value.code == 2


def test_help_exits_without_running(monkeypatch, capsys):
    monkeypatch.setattr(decider, "run", lambda **k: pytest.fail("caiu no modo ao vivo"))
    with pytest.raises(SystemExit) as e:
        decider.main(["--help"])
    assert e.value.code == 0 and "--replay" in capsys.readouterr().out


def test_missing_config_clear_error(tmp_path):
    with pytest.raises(SystemExit) as e:
        decider.main(["--config", str(tmp_path / "nope.json")])
    assert "config" in str(e.value)
