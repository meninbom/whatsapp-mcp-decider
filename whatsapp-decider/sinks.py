"""Sinks: para onde o decider entrega o evento quando uma conversa precisa do dono.

Cada plataforma é um adapter pequeno registrado por nome. Interface comum:

    class MySink(Sink):
        def send(self, event: dict) -> None: ...   # levanta SinkError em falha

O decider chama sink.deliver(event), que confere que o evento traz o bloco
untrusted_content (texto de terceiros marcado como não confiável) e depois
chama send(). Veja docs/ADDING-A-PLATFORM.md.
"""
import base64, hashlib, hmac, json, sys, time, urllib.error, urllib.request, uuid
from datetime import datetime

REGISTRY = {}
RETRY_STATUS = {429, 500, 502, 503, 504}
urlopen = urllib.request.urlopen  # substituído nos testes
_sleep = time.sleep


class SinkError(Exception):
    """Falha de entrega (a fila do decider reenvia depois)."""


class SinkConfigError(ValueError):
    """Config de sink inválida ou segredo obrigatório ausente (erro na partida)."""


def register(name):
    def deco(cls):
        cls.name = name
        REGISTRY[name] = cls
        return cls
    return deco


class Sink:
    name = "base"

    def __init__(self, options, key_lookup):
        self.options = options
        self.key = key_lookup

    def deliver(self, event):
        u = event.get("untrusted_content") if isinstance(event, dict) else None
        if not isinstance(u, dict) or not u.get("notice"):
            raise SinkError("evento sem untrusted_content/notice; recusado")
        self.send(event)

    def send(self, event):
        raise NotImplementedError

    def describe(self):
        return self.name

    # utilidades comuns ------------------------------------------------------------------------
    def require(self, opt):
        v = self.options.get(opt)
        if not v:
            raise SinkConfigError(f"sink '{self.name}': opção obrigatória '{opt}' ausente")
        return v

    def secret(self, opt="secret_name", required=False):
        name = self.options.get(opt)
        if not name:
            if required:
                raise SinkConfigError(f"sink '{self.name}': '{opt}' é obrigatório")
            return None
        v = self.key(name)
        if not v:
            raise SinkConfigError(f"sink '{self.name}': segredo '{name}' não encontrado (variável de ambiente ou cofre)")
        return v


def envelope(event, event_type):
    """Envelope JSON comum a todos os sinks HTTP (ver docs/ADDING-A-PLATFORM.md)."""
    return {"type": event_type, "occurredAt": datetime.now().astimezone().isoformat(), "data": event}


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def post(url, body, headers, timeout=20, retries=3, sign=None):
    """POST com retry em 429/5xx/erro de rede. sign(body) -> headers é chamado a cada tentativa
    (timestamps e ids novos). Levanta SinkError se não conseguir."""
    err = None
    for attempt in range(retries):
        h = {"Content-Type": "application/json", **headers, **(sign(body) if sign else {})}
        req = urllib.request.Request(url, data=body, method="POST", headers=h)
        try:
            with urlopen(req, timeout=timeout) as r:
                return r.status
        except urllib.error.HTTPError as e:
            if e.code not in RETRY_STATUS:
                raise SinkError(f"http {e.code}")
            err = f"http {e.code}"
        except Exception as e:
            err = type(e).__name__
        if attempt < retries - 1:
            _sleep(5 * (attempt + 1))
    raise SinkError(f"falhou após {retries} tentativas ({err})")


# ---- assinaturas ---------------------------------------------------------------------------------

def sign_openbot(secret):
    def sign(body):
        ts, did = str(int(time.time())), "wa-" + uuid.uuid4().hex
        sig = hmac.new(secret.encode(), f"{ts}.{did}.".encode() + body, hashlib.sha256).hexdigest()
        return {"x-openbot-timestamp": ts, "x-openbot-delivery-id": did, "x-openbot-signature": "sha256=" + sig}
    return sign


def sign_hmac_hex(secret, header="X-Signature", prefix="sha256=", timestamp_header=None):
    """HMAC-SHA256 em hex do corpo; com timestamp_header, assina "{ts}.{corpo}" e envia o ts."""
    def sign(body):
        out, msg = {}, body
        if timestamp_header:
            ts = str(int(time.time()))
            out[timestamp_header] = ts
            msg = f"{ts}.".encode() + body
        out[header] = prefix + hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()
        return out
    return sign


def standard_webhooks_key(secret):
    if secret.startswith("whsec_"):
        return base64.b64decode(secret[len("whsec_"):])
    return secret.encode()


def sign_standard_webhooks(secret):
    """Esquema Standard Webhooks: webhook-id, webhook-timestamp e
    webhook-signature = "v1," + base64(HMAC-SHA256(chave, "{id}.{ts}.{corpo}"))."""
    k = standard_webhooks_key(secret)
    def sign(body):
        mid, ts = "msg_" + uuid.uuid4().hex, str(int(time.time()))
        sig = base64.b64encode(hmac.new(k, f"{mid}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()
        return {"webhook-id": mid, "webhook-timestamp": ts, "webhook-signature": "v1," + sig}
    return sign


def sign_stripe_style(secret):
    """Estilo Stripe no header webhook-signature: "t=<unix s>,v1=<hex HMAC-SHA256(segredo, "{t}." + corpo)>".
    O segredo entra como string UTF-8 crua (o prefixo whsec_ NÃO é removido nem base64-decodado)."""
    def sign(body):
        ts = str(int(time.time()))
        sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
        return {"webhook-signature": f"t={ts},v1={sig}"}
    return sign


SCHEMES = ("none", "hmac_sha256_hex", "standard_webhooks", "stripe_style", "openbot")


# ---- adapters ------------------------------------------------------------------------------------

@register("openbot")
class OpenBotSink(Sink):
    """Webhook assinado de rotina do OpenBot (comportamento original)."""

    def __init__(self, options, key_lookup):
        super().__init__(options, key_lookup)
        self.url = self.require("url")
        self.event_type = options.get("event_type", "whatsapp.relevant")
        self._secret = self.key(options.get("secret_name") or "WHATSAPP_DECISION_WEBHOOK_SECRET")

    @property
    def dry_run(self):
        return not self._secret

    def describe(self):
        return "openbot (dry-run: sem segredo do webhook)" if self.dry_run else "openbot"

    def send(self, event):
        if self.dry_run:
            return  # compatível com a versão antiga: sem segredo, só registra
        post(self.url, encode(envelope(event, self.event_type)), {}, sign=sign_openbot(self._secret))


@register("generic_webhook")
class GenericWebhookSink(Sink):
    """Webhook HTTP genérico: URL, headers e assinatura configuráveis."""

    defaults = {}

    def __init__(self, options, key_lookup):
        super().__init__({**self.defaults, **options}, key_lookup)
        o = self.options
        self.url = self.require("url")
        self.event_type = o.get("event_type", "whatsapp.relevant")
        self.max_body = o.get("max_body_bytes")
        self.headers = dict(o.get("headers") or {})
        for h, spec in (o.get("header_secrets") or {}).items():
            spec = {"name": spec} if isinstance(spec, str) else spec
            v = self.key(spec["name"])
            if not v:
                raise SinkConfigError(f"sink '{self.name}': segredo '{spec['name']}' do header {h} não encontrado")
            self.headers[h] = spec.get("prefix", "") + v
        sig = dict(o.get("signature") or {"scheme": "none"})
        scheme = sig.get("scheme", "none")
        if scheme not in SCHEMES:
            raise SinkConfigError(f"sink '{self.name}': esquema de assinatura desconhecido {scheme!r} (use {', '.join(SCHEMES)})")
        self.scheme = scheme
        self.sign = None
        if scheme != "none":
            secret = self.key(sig.get("secret_name") or "")
            if not secret:
                if sig.get("optional"):
                    self.scheme = "none"  # segredo opcional ausente: envia sem assinatura
                else:
                    raise SinkConfigError(f"sink '{self.name}': segredo de assinatura '{sig.get('secret_name')}' não encontrado")
            elif scheme == "openbot":
                self.sign = sign_openbot(secret)
            elif scheme == "hmac_sha256_hex":
                self.sign = sign_hmac_hex(secret, sig.get("header", "X-Signature"), sig.get("prefix", "sha256="),
                                          sig.get("timestamp_header"))
            elif scheme == "stripe_style":
                self.sign = sign_stripe_style(secret)
            else:
                self.sign = sign_standard_webhooks(secret)

    def describe(self):
        return f"{self.name} (assinatura: {self.scheme})"

    def send(self, event):
        body = encode(envelope(event, self.event_type))
        if self.max_body and len(body) > self.max_body:
            raise SinkError(f"corpo com {len(body)} bytes passa do limite de {self.max_body}")
        post(self.url, body, self.headers, timeout=self.options.get("timeout_seconds", 20), sign=self.sign)


@register("grok_bot")
class GrokBotSink(GenericWebhookSink):
    """Preset do generic_webhook para gatilhos de webhook das automações do Grok.

    Segue o que a doc pública descreve (docs.grok.com/grok/automations/webhooks): assinatura
    Standard Webhooks (webhook-id / webhook-timestamp / webhook-signature "v1,<base64>"),
    segredo "whsec_...", corpo até 1 MiB, 202 = aceito. Formato do corpo é livre (JSON aqui).
    """
    defaults = {
        "event_type": "whatsapp.relevant",
        "max_body_bytes": 1024 * 1024,
        "signature": {"scheme": "standard_webhooks", "secret_name": "GROK_WEBHOOK_SECRET", "optional": True},
    }


@register("stdout")
class StdoutSink(Sink):
    """Debug: imprime o envelope em JSON numa linha."""

    def send(self, event):
        sys.stdout.write(json.dumps(envelope(event, self.options.get("event_type", "whatsapp.relevant")),
                                    ensure_ascii=False) + "\n")
        sys.stdout.flush()


@register("file")
class FileSink(Sink):
    """Debug: acrescenta o envelope num arquivo JSONL. Atenção: grava texto de terceiros em disco."""

    def __init__(self, options, key_lookup):
        super().__init__(options, key_lookup)
        self.path = self.require("path")

    def send(self, event):
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(envelope(event, self.options.get("event_type", "whatsapp.relevant")),
                                   ensure_ascii=False) + "\n")
        except OSError as e:
            raise SinkError(f"não consegui gravar {self.path}: {e}")


def build_sink(cfg, key_lookup):
    """Monta o sink a partir da config. Sem a seção "sink", usa os campos antigos
    (webhook_url, webhook_event_type, secret_name) com o adapter openbot."""
    spec = cfg.get("sink")
    if spec is None:
        spec = {"type": "openbot", "url": cfg.get("webhook_url"), "event_type": cfg.get("webhook_event_type", "whatsapp.relevant"),
                "secret_name": cfg.get("secret_name")}
    spec = dict(spec)
    kind = spec.pop("type", None)
    if kind not in REGISTRY:
        raise SinkConfigError(f"sink desconhecido {kind!r}; disponíveis: {', '.join(sorted(REGISTRY))}")
    return REGISTRY[kind](spec, key_lookup)
