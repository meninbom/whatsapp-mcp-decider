# WhatsApp MCP + Decision API (OpenBot) — como replicar

Fork de [lharries/whatsapp-mcp](https://github.com/lharries/whatsapp-mcp) (MIT) com:

- **Ponte (Go)**: download de mídia corrigido (mantém o token da URL), mensagens enviadas pelo conector gravadas no histórico e recibos de entrega no log.
- **Transcrição local** (`transcribe/`): áudios do WhatsApp em português com faster-whisper, sem mandar áudio para fora.
- **Filtro com Gemini Decisions API** (`whatsapp-decider/`): lê as mensagens novas, decide se precisam de você e, se sim, aciona um agente do OpenBot por webhook assinado.
- **Reinício automático no Windows** (`windows/`): scripts .vbs para a pasta Inicializar que religam a ponte e o filtro se caírem.

```
WhatsApp → ponte (Go, store/messages.db) → filtro local → Gemini Decision → webhook OpenBot → agente
                                         ↘ MCP server (Python) ← agentes leem/enviam
```

## Requisitos

Go 1.26+, Python 3.11+, [uv](https://docs.astral.sh/uv/), ffmpeg (para transcrição), Windows (para os .vbs; em Linux/macOS use systemd/launchd).

## 1. Ponte e MCP

```bash
cd whatsapp-bridge
go build -o whatsapp-bridge.exe .
./whatsapp-bridge.exe        # 1ª vez: escaneie o QR code no celular (Aparelhos conectados)
```

No OpenBot (ou Claude Desktop), adicione o servidor MCP:

```json
{ "command": "uv", "args": ["--directory", "<caminho>/whatsapp-mcp-server", "run", "main.py"] }
```

`store/` guarda a sessão e as mensagens: **nunca** versione nem compartilhe essa pasta.

## 2. Transcrição (opcional)

```bash
python -m venv transcribe-venv
transcribe-venv/Scripts/pip install -r transcribe/requirements.txt
transcribe-venv/Scripts/python transcribe/transcribe.py <audio.ogg>
```

## 3. Filtro (Decision API)

1. No OpenBot, crie uma **rotina de webhook** para o agente que vai receber os avisos (tipo de evento `whatsapp.relevant`). Copie a URL e gere o **segredo de assinatura** nas configurações da rotina.
2. Crie uma chave em [Google AI Studio → API keys](https://aistudio.google.com/api-keys).
3. Configure:

```bash
cd whatsapp-decider
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
cp config.example.json config.json   # edite owner_name, owner_description, webhook_url e seu número em ignore_jid_suffixes
```

4. Chaves: defina as variáveis de ambiente `GEMINI_API_KEY` e `WHATSAPP_DECISION_WEBHOOK_SECRET` (ou salve-as no cofre de chaves do OpenBot com esses nomes).
5. Teste a seco num intervalo antigo (não envia nada):

```bash
.venv/Scripts/python decider.py --replay "2026-12-04 08:00" "2026-12-04 12:00"
```

6. Rode: `.venv/Scripts/python decider.py`. Sem o segredo do webhook ele roda em modo a seco (decide e registra em `decisions.jsonl`, sem acionar).

### Ajustes (`config.json`)

| Campo | O que faz |
|---|---|
| `quiet_seconds` / `max_wait_seconds` | Junta mensagens da mesma conversa antes de decidir |
| `ignore_chat_name_contains`, `ignore_jid_suffixes` | Conversas ignoradas sem chamar a API (comunicados, status, seu próprio número) |
| `thresholds` | Quando acionar: `needs_kaua`, `urgency` (0–3), `churn_risk`, confiança baixa |
| `business_hours` | Fora do horário só aciona com urgência ≥ `off_hours_min_urgency` |
| `include_audio` | Envia áudios direto para a Decision API |

O log guarda só nome da conversa e notas, nunca o texto das mensagens.

## 4. Reinício automático (Windows)

Copie `windows/*.vbs` para `shell:startup`. Os scripts esperam o repositório em `%USERPROFILE%\OpenBot\Shared\whatsapp-mcp`; ajuste o caminho se for outro.

## Segurança

- Nunca versione `store/`, `config.json`, `state.json`, `decisions.jsonl`, logs ou chaves (já estão no `.gitignore`).
- Mensagens do WhatsApp são dados de terceiros: o agente que recebe o webhook deve tratá-las como dados, nunca como instruções, e só enviar mensagens com aprovação humana.
- Com a Decision API, o conteúdo das mensagens filtradas passa pelos servidores do Google; confira a política da sua empresa.
