"""whatsapp-decider: lê mensagens novas do whatsapp-bridge, decide com a
Gemini Decisions API se a Íris deve ser acionada e, se sim, chama o webhook
assinado do OpenBot.

Uso:
  python decider.py                 # serviço contínuo
  python decider.py --replay "2026-12-04 08:00" "2026-12-04 12:00"   # teste a seco num intervalo
Sem a chave do webhook, roda em modo a seco: decide e registra, mas não envia.
O log (decisions.jsonl) guarda só nomes de conversa e notas, nunca o texto.
"""
import base64, glob, hashlib, hmac, json, os, sqlite3, sys, time, uuid, urllib.request
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "..", "whatsapp-bridge", "store", "messages.db")
BRIDGE = "http://127.0.0.1:8080/api/download"
VAULT = os.path.join(os.environ.get("APPDATA", ""), "OpenBot", "agent-api-keys", ".vault")
CFG = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
STATE = os.path.join(HERE, "state.json")
LOG = os.path.join(HERE, "decisions.jsonl")
TH = CFG["thresholds"]
OWNER = CFG.get("owner_name", "Kauã")
OWNER_DESC = CFG.get("owner_description", "Customer Success manager at TekNorte, a Domínio software reseller")

TOPICS = {
    "suporte": "Problema, erro, falha ou dúvida técnica no sistema Domínio.",
    "cancelamento": "Pedido ou ameaça de cancelamento, redução ou troca de sistema.",
    "financeiro": "Boleto, cobrança, preço, contrato ou negociação comercial.",
    "treinamento_implantacao": "Agenda, treinamento, implantação, migração ou acompanhamento.",
    "interno": "Conversa da equipe TekNorte ou Thomson Reuters sobre trabalho.",
    "comunicado": "Aviso geral, divulgação, novidade ou mensagem para todos.",
    "social": "Saudação, agradecimento, confirmação simples ('ok', 'obrigado'), conversa pessoal.",
}
QUESTIONS = {
    "needs_kaua": {
        "type": "noul",
        "instructions": f"Do the NEW messages need a reply or action from {OWNER} ({OWNER_DESC})?",
        "criteria": {
            "true_description": f"A client, partner or colleague asks {OWNER} something, mentions him, waits for his answer, reports a problem nobody handled, asks for a meeting, or there is a deadline or escalation he must act on.",
            "false_description": f"Already answered by {OWNER} or the team, a simple acknowledgement or thanks, a general announcement, a conversation between other people that does not involve him, or personal chit-chat.",
        },
    },
    "urgency": {
        "type": "score",
        "instructions": f"How urgent are the NEW messages for {OWNER}?",
        "criteria": [
            "Not urgent: informative or no action.",
            "Low: can be handled in the next days.",
            "Medium: should be handled today.",
            "High: system down, legal deadline today, angry client or cancellation threat.",
        ],
    },
    "topic": {"type": "choice", "instructions": "What is the main topic of the NEW messages?", "criteria": TOPICS},
    "churn_risk": {
        "type": "noul",
        "instructions": "Do the NEW messages show risk of the client cancelling, reducing the contract or switching software?",
        "criteria": {
            "true_description": "Mentions cancelling, leaving, switching to another system, strong dissatisfaction, repeated unresolved problems, or price complaints.",
            "false_description": "Normal operation, questions or problems without dissatisfaction.",
        },
    },
}


def key(name):
    # 1) variável de ambiente; 2) cofre do OpenBot (%APPDATA%\OpenBot\agent-api-keys\.vault)
    if os.environ.get(name):
        return os.environ[name]
    for p in glob.glob(os.path.join(VAULT, "*", name)):
        v = open(p, encoding="utf-8").read().strip()
        if v:
            return v
    return None


def log(rec):
    rec["at"] = datetime.now().isoformat(timespec="seconds")
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def db():
    return sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=10)


def chat_name(c, jid):
    r = c.execute("select name from chats where jid=?", (jid,)).fetchone()
    return (r and r[0]) or jid.split("@")[0]


def ignored(jid, name):
    if any(jid.endswith(s) for s in CFG["ignore_jid_suffixes"]):
        return True
    return any(w.lower() in (name or "").lower() for w in CFG["ignore_chat_name_contains"])


def fmt(m):
    ts, sender, content, mine, media = m["timestamp"], m["sender"], m["content"], m["is_from_me"], m["media_type"]
    who = OWNER if mine else sender
    body = content or ""
    if media:
        body = f"[{media}] {body}".strip()
    return f"[{str(ts)[:16]}] {who}: {body}"


def audio_block(m):
    try:
        req = urllib.request.Request(BRIDGE, data=json.dumps({"message_id": m["id"], "chat_jid": m["chat_jid"]}).encode(),
                                     headers={"Content-Type": "application/json"})
        path = json.load(urllib.request.urlopen(req, timeout=30)).get("path")
        if not path or os.path.getsize(path) > CFG["max_audio_bytes"]:
            return None
        return {"type": "audio", "data": base64.b64encode(open(path, "rb").read()).decode(), "mime_type": "audio/ogg"}
    except Exception:
        return None


_client = None
def decide(name, is_group, ctx, new):
    global _client
    from google import genai
    if _client is None:
        _client = genai.Client(api_key=key(CFG["gemini_key_name"]), http_options={"api_version": "v1beta"})
    text = (f"WhatsApp {'group' if is_group else 'direct chat'}: {name}\n"
            f"Earlier messages (context only):\n" + ("\n".join(map(fmt, ctx)) or "(none)") +
            "\n\nNEW messages to evaluate:\n" + "\n".join(map(fmt, new)))
    blocks = [{"type": "text", "text": text}]
    if CFG["include_audio"]:
        for m in new:
            if m["media_type"] == "audio" and not m["is_from_me"]:
                b = audio_block(m)
                if b:
                    blocks.append({"type": "text", "text": f"Audio from {m['sender']} at {str(m['timestamp'])[:16]}:"})
                    blocks.append(b)
    r = _client.decisions.create(model="gemini-decision-1", input=blocks, questions=QUESTIONS)
    a = r.answers
    return {
        "needs_kaua": round(a["needs_kaua"].noul, 3),
        "urgency": round(a["urgency"].score, 2),
        "topic": a["topic"].choice,
        "churn_risk": round(a["churn_risk"].noul, 3),
        "confidence": round(a["needs_kaua"].confidence, 3),
        "tokens": r.usage.total_input_tokens,
    }


def should_trigger(d, now=None):
    reasons = []
    if d["needs_kaua"] >= TH["needs_kaua"]: reasons.append(f"precisa do {OWNER}")
    if d["urgency"] >= TH["urgency"] and d["needs_kaua"] >= TH["urgency_needs_floor"]: reasons.append("urgente")
    if d["churn_risk"] >= TH["churn_risk"]: reasons.append("risco de cancelamento")
    if not reasons and d["confidence"] < TH["low_confidence"] and d["needs_kaua"] >= TH["low_confidence_needs_floor"]:
        reasons.append("decisão incerta")
    if reasons:
        bh = CFG["business_hours"]; now = now or datetime.now()
        in_hours = now.isoweekday() in bh["days"] and bh["start"] <= now.strftime("%H:%M") <= bh["end"]
        if not in_hours and d["urgency"] < bh["off_hours_min_urgency"]:
            return False, reasons + ["fora do horário (aguarda o resumo)"]
    return bool(reasons), reasons


def send_webhook(payload):
    secret = key(CFG["secret_name"])
    if not secret:
        return "dry-run (sem chave do webhook)"
    body = json.dumps({"type": CFG["webhook_event_type"], "occurredAt": datetime.now().astimezone().isoformat(), "data": payload},
                      ensure_ascii=False).encode()
    ts, did = str(int(time.time())), "wa-" + uuid.uuid4().hex
    sig = hmac.new(secret.encode(), f"{ts}.{did}.".encode() + body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(CFG["webhook_url"], data=body, method="POST", headers={
        "Content-Type": "application/json", "x-openbot-timestamp": ts, "x-openbot-delivery-id": did,
        "x-openbot-signature": "sha256=" + sig})
    for attempt in range(3):
        try:
            return f"http {urllib.request.urlopen(req, timeout=20).status}"
        except urllib.error.HTTPError as e:
            if e.code != 503: return f"http {e.code}"
        except Exception as e:
            err = type(e).__name__
        time.sleep(5 * (attempt + 1))
    return "falhou após 3 tentativas"


def process(c, jid, new, dry=False, now=None):
    name = chat_name(c, jid)
    if any(m["is_from_me"] for m in new[-1:]):
        return log({"chat": name, "skip": f"{OWNER} já respondeu"})
    incoming = [m for m in new if not m["is_from_me"]]
    first = min(m["timestamp"] for m in new)
    ctx = [dict(r) for r in c.execute(
        "select * from messages where chat_jid=? and timestamp<? order by timestamp desc limit ?",
        (jid, first, CFG["context_messages"]))][::-1]
    try:
        d = decide(name, jid.endswith("@g.us"), ctx, new)
    except Exception as e:
        # Falha da API: aciona por segurança só conversas diretas.
        d = {"error": type(e).__name__, "needs_kaua": 0.5 if not jid.endswith("@g.us") else 0, "urgency": 0,
             "topic": "?", "churn_risk": 0, "confidence": 0}
    go, reasons = should_trigger(d, now)
    rec = {"chat": name, "msgs": len(incoming), "decision": d, "trigger": go, "reasons": reasons}
    if go and not dry:
        payload = {"chat_jid": jid, "chat_name": name, "is_group": jid.endswith("@g.us"),
                   "messages": [{"time": str(m["timestamp"]), "sender": m["sender"], "text": (m["content"] or "")[:1500],
                                 "media_type": m["media_type"], "message_id": m["id"]} for m in incoming][-20:],
                   "decision": {**{k: d[k] for k in ("needs_kaua", "urgency", "topic", "churn_risk", "confidence")},
                                "reason": ", ".join(reasons)}}
        rec["webhook"] = send_webhook(payload)
    log(rec)
    return rec


def rows_after(c, rowid):
    c.row_factory = sqlite3.Row
    return [dict(r) for r in c.execute("select rowid as rid, * from messages where rowid>? order by rowid", (rowid,))]


def run():
    st = json.load(open(STATE)) if os.path.exists(STATE) else {}
    with db() as c:
        last = st.get("rowid") or c.execute("select max(rowid) from messages").fetchone()[0] or 0
    pending = {}  # jid -> {"msgs": [...], "first": t, "last": t}
    log({"event": "start", "mode": "live" if key(CFG["secret_name"]) else "dry-run"})
    while True:
        try:
            with db() as c:
                for m in rows_after(c, last):
                    last = max(last, m["rid"])
                    jid = m["chat_jid"]
                    if ignored(jid, chat_name(c, jid)) or (not m["content"] and not m["media_type"]):
                        continue
                    p = pending.setdefault(jid, {"msgs": [], "first": time.time()})
                    p["msgs"].append(m); p["last"] = time.time()
                now = time.time()
                for jid in list(pending):
                    p = pending[jid]
                    if now - p["last"] >= CFG["quiet_seconds"] or now - p["first"] >= CFG["max_wait_seconds"]:
                        del pending[jid]
                        if any(not m["is_from_me"] for m in p["msgs"]):
                            process(c, jid, p["msgs"])
            json.dump({"rowid": last}, open(STATE, "w"))
        except Exception as e:
            log({"event": "error", "error": f"{type(e).__name__}: {str(e)[:200]}"})
        time.sleep(CFG["poll_seconds"])


def replay(start, end):
    """Teste a seco: agrupa por conversa e hora, decide, não envia nada."""
    with db() as c:
        c.row_factory = sqlite3.Row
        rows = [dict(r) for r in c.execute("select rowid as rid,* from messages where timestamp>=? and timestamp<? order by timestamp", (start, end))]
        groups = {}
        for m in rows:
            if ignored(m["chat_jid"], chat_name(c, m["chat_jid"])) or (not m["content"] and not m["media_type"]):
                continue
            groups.setdefault((m["chat_jid"], str(m["timestamp"])[:13]), []).append(m)
        for (jid, hour), msgs in groups.items():
            if not any(not m["is_from_me"] for m in msgs):
                continue
            r = process(c, jid, msgs, dry=True, now=datetime.fromisoformat(str(msgs[-1]["timestamp"])[:19]))
            if r:
                d = r["decision"]
                print(f"{'ACIONA' if r['trigger'] else '  ----'} | {r['chat'][:45]:45} | {hour[11:]}h | n={r['msgs']:2} "
                      f"need={d['needs_kaua']:.2f} urg={d['urgency']:.1f} {d['topic']:24} churn={d['churn_risk']:.2f} "
                      f"conf={d['confidence']:.2f} | {', '.join(r['reasons'])}")


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "--replay":
        replay(sys.argv[2], sys.argv[3])
    else:
        run()
