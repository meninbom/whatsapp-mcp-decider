# whatsapp-mcp-decider

Fork de [lharries/whatsapp-mcp](https://github.com/lharries/whatsapp-mcp) (licença MIT, mantida em [LICENSE](LICENSE)).
O README original do upstream está em [docs/UPSTREAM-README.md](docs/UPSTREAM-README.md).

O que este fork acrescenta:

- **Ponte (Go, `whatsapp-bridge/`)**: download de mídia corrigido, mensagens enviadas gravadas no histórico e
  **API REST protegida por token** (`X-Bridge-Token`).
- **Servidor MCP (Python, `whatsapp-mcp-server/`)**: **somente leitura por padrão**. O `send_message` só aparece
  com `WHATSAPP_MCP_ENABLE_SEND=1`.
- **Filtro (`whatsapp-decider/`)**: lê as mensagens novas, decide com a Gemini Decisions API se precisam de você e
  avisa uma plataforma de agente (OpenBot, webhook genérico, Grok, stdout/arquivo; ver
  [docs/SINKS.md](docs/SINKS.md)). **Fail-closed**: sem decisão válida, nunca aciona.
- **Transcrição local (`transcribe/`)**: áudios em português com faster-whisper, sem sair da máquina.
- **Reinício automático**: `.vbs` para Windows (`windows/`) e launchd para macOS (`macos/`, ver
  [docs/MACOS-INTEL.md](docs/MACOS-INTEL.md)).
- **CI**: build e testes em Ubuntu e macOS Intel (x86_64).

```
WhatsApp → ponte (Go, store/messages.db) → filtro → Gemini Decisions API → webhook (OpenBot, …) → agente
                                         ↘ servidor MCP (Python) ← agentes leem (enviar só com opt-in)
```

**Como instalar e configurar:** veja [SETUP-PT.md](SETUP-PT.md).

## Segurança, em uma linha cada

- Mensagens do WhatsApp são dados de terceiros e podem conter *prompt injection*. Por isso o envio pelo MCP é
  opt-in e o webhook entrega o texto dentro de `untrusted_content`, com um aviso para o agente nunca seguir
  instruções que estejam ali.
- Com `audio_mode: "gemini"`, os áudios dos clientes vão para o Google. Com `"local"` (padrão do exemplo),
  eles são transcritos na sua máquina e só o texto vai para a API.
- Nunca versione `store/` (sessão do WhatsApp, `bridge-token`), `qr.txt`, `config.json`, logs ou chaves.

## Licença

MIT. Copyright do código original: Luke Harries e contribuidores do upstream. Veja [LICENSE](LICENSE).
