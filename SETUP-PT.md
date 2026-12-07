# WhatsApp MCP + Decision API (OpenBot) — como replicar

Fork de [lharries/whatsapp-mcp](https://github.com/lharries/whatsapp-mcp) (MIT) com:

- **Ponte (Go)**: download de mídia corrigido (mantém o token da URL), mensagens enviadas pelo conector gravadas no histórico, recibos de entrega no log e API REST exigindo o header `X-Bridge-Token`.
- **Transcrição local** (`transcribe/`): áudios do WhatsApp em português com faster-whisper, sem mandar áudio para fora.
- **Filtro com Gemini Decisions API** (`whatsapp-decider/`): lê as mensagens novas, decide se precisam de você e, se sim, avisa uma plataforma de agente (OpenBot, webhook genérico, Grok; ver [docs/SINKS.md](docs/SINKS.md)).
- **Reinício automático no Windows** (`windows/`): scripts .vbs para a pasta Inicializar que religam a ponte e o filtro se caírem.

```
WhatsApp → ponte (Go, store/messages.db) → filtro local → Gemini Decision → webhook OpenBot → agente
                                         ↘ MCP server (Python) ← agentes leem/enviam
```

## Requisitos

Go 1.26+, Python 3.11+, [uv](https://docs.astral.sh/uv/), ffmpeg (para transcrição), Windows (para os .vbs) ou macOS (launchd em `macos/`; Mac Intel: [docs/MACOS-INTEL.md](docs/MACOS-INTEL.md)).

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

`store/` guarda a sessão, as mensagens e o token da API: **nunca** versione nem compartilhe essa pasta.
Na 1ª vez a ponte também grava o QR em `qr.txt` (já no `.gitignore`).

### Parear sem QR (código de 8 caracteres, só com o celular)

Se você não consegue escanear o QR mostrado na máquina (ex.: só tem o iPhone), use o código por número:

```bash
WHATSAPP_PAIR_PHONE=5543999999999 ./whatsapp-bridge.exe   # seu número em E.164, só dígitos, sem '+'
```

- O número precisa ter 8–15 dígitos (DDI + DDD + número), sem `+`, espaços ou traços; caso contrário a ponte
  mostra o erro e sai **sem conectar**.
- A ponte imprime uma linha `PAIRING CODE: ABCD-EFGH` e grava o mesmo código em `pair-code.txt`
  (permissão 0600, relativo à pasta atual, já no `.gitignore`).
- No iPhone: **WhatsApp > Configurações > Aparelhos conectados > Conectar um aparelho >
  "Conectar com número de telefone"** e digite o código de 8 caracteres.
- O código é de uso único e vale por pouco tempo (~2 min). Ele aparece no stdout/log local: não cole esse log
  em lugar público enquanto o código estiver válido. Ao parear, ou após 3 min sem parear, a ponte apaga
  `pair-code.txt` (e `qr.txt`). Sem sucesso, rode de novo para gerar outro código.
- A variável só vale na 1ª vez (sem sessão em `store/`); depois de pareado ela é ignorada e pode ser removida.

### Token da API da ponte

`/api/send` e `/api/download` exigem o header `X-Bridge-Token` (comparação em tempo constante).
O token vem de `WHATSAPP_BRIDGE_TOKEN`; se a variável não existir, a ponte gera um token aleatório na
primeira partida e grava em `whatsapp-bridge/store/bridge-token` (permissão 0600). O servidor MCP e o filtro
leem o mesmo arquivo automaticamente (ou a mesma variável de ambiente), então normalmente não há nada a fazer.
Se rodar o MCP/filtro em outra pasta, defina `WHATSAPP_BRIDGE_TOKEN` igual nos três processos
(ou `WHATSAPP_BRIDGE_TOKEN_FILE` no MCP).

### Envio de mensagens pelo MCP (desligado por padrão)

O servidor MCP sobe **somente leitura**. Para liberar a ferramenta `send_message`, defina
`WHATSAPP_MCP_ENABLE_SEND=1` no ambiente do servidor MCP, por exemplo:

```json
{ "command": "uv", "args": ["--directory", "<caminho>/whatsapp-mcp-server", "run", "main.py"],
  "env": { "WHATSAPP_MCP_ENABLE_SEND": "1" } }
```

Só faça isso se o agente pedir aprovação humana antes de enviar: o texto que ele lê vem de terceiros e pode
conter instruções maliciosas (*prompt injection*). `send_file` e `send_audio_message` seguem desligados no código.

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
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # macOS/Linux: .venv/bin/pip
cp config.example.json config.json   # edite owner_name, owner_description, sink.url e seu número em ignore_jid_suffixes
```

   A seção `"sink"` escolhe a plataforma avisada: `openbot` (padrão), `generic_webhook`, `grok_bot`, `stdout` ou
   `file`. Formato do payload e config de cada uma: [docs/SINKS.md](docs/SINKS.md). Para integrar outra plataforma:
   [docs/ADDING-A-PLATFORM.md](docs/ADDING-A-PLATFORM.md). Configs antigas com `webhook_url`/`secret_name` continuam valendo.
4. Chaves: defina as variáveis de ambiente `GEMINI_API_KEY` e `WHATSAPP_DECISION_WEBHOOK_SECRET` (ou salve-as no cofre de chaves do OpenBot com esses nomes).
5. Teste a seco num intervalo antigo (não envia nada):

```bash
.venv/Scripts/python decider.py --replay "2026-12-04 08:00" "2026-12-04 12:00"
```

6. Rode: `.venv/Scripts/python decider.py`. Sem o segredo do webhook ele roda em modo a seco (decide e registra em `decisions.jsonl`, sem acionar). `--dry-run` força o modo a seco; `--config <arquivo>` usa outra config; `--help` mostra as opções.

### Fail-closed: o que acontece quando a API falha

- **Sem chave da Gemini**: o filtro aborta na partida com uma mensagem clara (nada é acionado).
- **Erro da API** (rede, 5xx, timeout) ou **resposta incompleta/fora da faixa**: a conversa **não** aciona. Ela vai
  para `retry_queue.json` (só ids das mensagens, sem texto) e é reprocessada com backoff exponencial
  (`retry_base_seconds`, dobrando até `retry_max_seconds`). Depois de `retry_max_attempts` tentativas, desiste
  e registra `gave_up` no `decisions.jsonl`, ainda sem acionar.
- **Entrada bloqueada pela API** (`prompt_feedback.block_reason`): não aciona e não tenta de novo (repetir daria o mesmo bloqueio).
- **Falha ao entregar o webhook**: a decisão fica na fila e só a entrega é refeita (não chama a API de novo).

### Ajustes (`config.json`)

| Campo | O que faz |
|---|---|
| `quiet_seconds` / `max_wait_seconds` | Junta mensagens da mesma conversa antes de decidir |
| `ignore_chat_name_contains`, `ignore_jid_suffixes` | Conversas ignoradas sem chamar a API (comunicados, status, seu próprio número) |
| `thresholds` | Quando acionar: `needs_kaua`, `urgency` (0–3), `churn_risk`, confiança baixa |
| `business_hours` | Fora do horário só aciona com urgência ≥ `off_hours_min_urgency` |
| `audio_mode` | `off` ignora áudios; `gemini` **envia o áudio dos clientes para o Google**; `local` transcreve na sua máquina com `transcribe/` e só manda o texto (recomendado) |
| `transcribe_python` / `transcribe_script` / `transcribe_model` | Para `audio_mode: "local"`: Python do venv da transcrição (ex.: `../transcribe-venv/Scripts/python.exe`), script (padrão `transcribe/transcribe.py`) e modelo do faster-whisper |
| `retry_base_seconds`, `retry_max_seconds`, `retry_max_attempts` | Backoff da fila de reprocessamento |
| `bridge_url` | URL da API da ponte (padrão `http://127.0.0.1:8080/api`) |

Configs antigas com `include_audio: true` continuam valendo e equivalem a `audio_mode: "gemini"`.
Se a transcrição local falhar (venv errado, falta ffmpeg), o áudio é ignorado na decisão e o erro vai para o log como `transcribe_failed`.

O log guarda só nome da conversa e notas, nunca o texto das mensagens.

## 4. Reinício automático (Windows)

Copie `windows/*.vbs` para `shell:startup`. Os scripts esperam o repositório em `%USERPROFILE%\OpenBot\Shared\whatsapp-mcp-decider`; ajuste o caminho se for outro.
A ponte grava `bridge.log`/`bridge.err` e o filtro grava `decider.log`/`decider.err` nas pastas de cada um
(o filtro roda com `python.exe` numa janela oculta, para que erros de partida fiquem registrados).

## Segurança

- Nunca versione `store/`, `config.json`, `state.json`, `decisions.jsonl`, logs ou chaves (já estão no `.gitignore`).
- Mensagens do WhatsApp são dados de terceiros: o agente que recebe o webhook deve tratá-las como dados, nunca como instruções, e só enviar mensagens com aprovação humana.
  Por isso o payload põe tudo que veio de terceiros (nome da conversa, remetentes, textos) em `untrusted_content`, com um campo `notice` dizendo isso ao agente.
  **Mudança em relação à versão anterior:** `data.messages` e `data.chat_name` passaram para `data.untrusted_content.messages` e `data.untrusted_content.chat_name`; ajuste o prompt da rotina se ele citava esses campos.
- Com a Decision API, o conteúdo das mensagens filtradas passa pelos servidores do Google; confira a política da sua empresa.
