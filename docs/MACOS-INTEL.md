# Rodando num Mac Intel (x86_64)

Testado no CI (GitHub Actions, runner `macos-26-intel`, `uname -m` = `x86_64`): build da ponte com cgo,
`go vet`/`go test`, pytest do filtro e do servidor MCP. Veja `.github/workflows/ci.yml`.

## Requisitos

- **Homebrew** (em Mac Intel fica em `/usr/local`): https://brew.sh
- **Go** ≥ a versão do `whatsapp-bridge/go.mod` (hoje 1.26): `brew install go`
- **Python 3.11+**: `brew install python@3.11` (ou 3.12/3.13)
- **uv** (servidor MCP): `brew install uv`
- **Xcode Command Line Tools** (compilador C para o cgo do go-sqlite3): `xcode-select --install`
- **ffmpeg** (só para `audio_mode: "local"` e envio de áudio): `brew install ffmpeg`

Confira: `uname -m` deve mostrar `x86_64`; `which go python3` deve apontar para `/usr/local/bin`.

## Instalação

```bash
git clone <este repositório> ~/whatsapp-mcp-decider
cd ~/whatsapp-mcp-decider

# Ponte (1ª vez à mão, para escanear o QR)
cd whatsapp-bridge && go build -o whatsapp-bridge . && ./whatsapp-bridge
# Ctrl+C depois de conectar. A ponte cria store/bridge-token (token da API REST).
# Sem como escanear o QR (só iPhone)? Pareie por código:
#   WHATSAPP_PAIR_PHONE=5543999999999 ./whatsapp-bridge   (E.164, só dígitos, sem '+')
# e no iPhone: WhatsApp > Configurações > Aparelhos conectados > Conectar um aparelho >
# "Conectar com número de telefone" > digite o código de 8 caracteres (também em pair-code.txt).
# Detalhes em SETUP-PT.md ("Parear sem QR").

# Filtro
cd ../whatsapp-decider
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp config.example.json config.json   # edite (ver SETUP-PT.md)

# Servidor MCP
cd ../whatsapp-mcp-server && uv sync
```

**Por que não cross-compilar?** A ponte usa `github.com/mattn/go-sqlite3`, que exige cgo. Com `CGO_ENABLED=0`
o binário até compila, mas falha ao abrir o banco. Compile no próprio Mac (como acima) ou baixe o artefato
`whatsapp-bridge-darwin-amd64` do job macOS do CI (binário sem assinatura: o Gatekeeper pode pedir
`xattr -d com.apple.quarantine whatsapp-bridge-darwin-amd64`).

### Transcrição local (opcional)

```bash
python3 -m venv transcribe-venv && transcribe-venv/bin/pip install -r transcribe/requirements.txt
```

No `config.json`: `"audio_mode": "local"` e `"transcribe_python": "../transcribe-venv/bin/python"`.
As versões fixadas instalam no Intel só com wheels (o CI confere). Detalhe: o `onnxruntime` parou de publicar
wheels macOS x86_64 depois da 1.23.x, então no Mac Intel o pip escolhe a 1.23.2; se um dia isso quebrar, use
`audio_mode: "off"` (ou `"gemini"`, sabendo que o áudio vai para o Google).

## Chaves

O launchd não herda as variáveis do seu shell. Crie um arquivo de ambiente só seu:

```bash
mkdir -p ~/.config/whatsapp-mcp-decider
cat > ~/.config/whatsapp-mcp-decider/env <<'EOF'
GEMINI_API_KEY=...
WHATSAPP_DECISION_WEBHOOK_SECRET=...
EOF
chmod 600 ~/.config/whatsapp-mcp-decider/env
```

(Outro caminho: defina `WHATSAPP_DECIDER_ENV`.) Os scripts `macos/run-*.sh` carregam esse arquivo.

## Iniciar sozinho no login (launchd)

```bash
macos/install-launchd.sh            # instala e inicia ponte + filtro
macos/install-launchd.sh uninstall  # para e remove
launchctl print gui/$(id -u)/com.whatsapp-mcp-decider.decider | head   # status
tail -f macos/logs/decider.err
```

Os plists em `macos/` são modelos (`__REPO__` é trocado pelo caminho do repositório na instalação). O launchd religa
os processos se caírem (`KeepAlive`, 15 s entre tentativas), como os `.vbs` no Windows. Logs em `macos/logs/`.

Sem launchd, rode à mão: `macos/run-bridge.sh` e `macos/run-decider.sh` (aceita `--dry-run`, `--replay ...`).
