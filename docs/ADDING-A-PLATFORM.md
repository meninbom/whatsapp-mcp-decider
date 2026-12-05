# Adicionando uma nova plataforma (sink)

Antes de escrever código, veja se dá para usar o `generic_webhook` só com config (URL, headers,
`header_secrets` e um dos esquemas de assinatura em [SINKS.md](SINKS.md)). Muitas plataformas cabem nele.
Se a plataforma tem um jeito fixo de assinar, faça um **preset** (como o `grok_bot`); só escreva um sink do zero
se o transporte for outro (fila, SDK, e-mail...).

## 1. Preset de webhook (o caso comum)

Em `whatsapp-decider/sinks.py`:

```python
@register("minha_plataforma")
class MinhaPlataformaSink(GenericWebhookSink):
    """Uma linha dizendo de onde vêm os detalhes (link da doc oficial)."""
    defaults = {
        "event_type": "whatsapp.relevant",
        "max_body_bytes": 1024 * 1024,
        "signature": {"scheme": "hmac_sha256_hex", "secret_name": "MINHA_PLATAFORMA_SECRET",
                      "header": "X-Signature", "prefix": "sha256="},
    }
```

O que o usuário põe na config sobrescreve os `defaults`.

## 2. Sink do zero

```python
@register("meu_sink")
class MeuSink(Sink):
    def __init__(self, options, key_lookup):
        super().__init__(options, key_lookup)
        self.url = self.require("url")            # SinkConfigError se faltar (aborta na partida)
        self.token = self.secret("token_name", required=True)

    def send(self, event):
        body = encode(envelope(event, self.options.get("event_type", "whatsapp.relevant")))
        post(self.url, body, {"Authorization": "Bearer " + self.token})   # SinkError em falha
```

Regras:

- **Interface:** `send(event) -> None`. Falha de entrega levanta `SinkError` (o filtro reenvia depois pela fila);
  config errada ou segredo ausente levanta `SinkConfigError` no `__init__` (o filtro aborta na partida, com a mensagem).
- **Não** sobrescreva `deliver()`: é ele que recusa eventos sem `untrusted_content`. Envie o evento inteiro, com
  `untrusted_content` (o texto de terceiros e o aviso). Se a plataforma tiver um campo próprio para "dados não
  confiáveis" ou para o prompt do sistema, ponha o `notice` lá também, nunca o texto das mensagens como instrução.
- Segredos só por nome (`self.secret(...)`/`self.key(nome)`), nunca o valor no `config.json`.
- Não invente detalhes da API da plataforma. Se a doc não diz algo (formato do corpo, se a assinatura é
  obrigatória), deixe configurável e escreva isso em [SINKS.md](SINKS.md).

## 3. Testes

Em `whatsapp-decider/tests/test_sinks.py`, use as fixtures `http` (troca `sinks.urlopen` por um falso, sem rede)
e `event`:

```python
def test_meu_sink(http, event):
    sinks.build_sink({"sink": {"type": "meu_sink", "url": "https://x", "token_name": "T"}},
                     keys(T="abc")).deliver(event)
    assert http.header("Authorization") == "Bearer abc"
    assert_untrusted(http.body())
```

Teste pelo menos: requisição/assinatura corretas, `untrusted_content` presente, segredo ausente e erro HTTP.
Rode `python -m pytest whatsapp-decider/tests`.

## 4. Documentação

Acrescente uma seção em [SINKS.md](SINKS.md) com a config de exemplo, o que é documentado pela plataforma (com
link e data da consulta) e o que ficou genérico.
