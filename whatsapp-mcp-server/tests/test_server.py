import asyncio, importlib, os, sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load_main(monkeypatch, enable=None):
    if enable is None:
        monkeypatch.delenv("WHATSAPP_MCP_ENABLE_SEND", raising=False)
    else:
        monkeypatch.setenv("WHATSAPP_MCP_ENABLE_SEND", enable)
    sys.modules.pop("main", None)
    return importlib.import_module("main")


def tool_names(mod):
    return {t.name for t in asyncio.run(mod.mcp.list_tools())}


def test_send_disabled_by_default(monkeypatch):
    names = tool_names(load_main(monkeypatch))
    assert "send_message" not in names
    assert {"list_messages", "list_chats", "download_media"} <= names
    assert not {"send_file", "send_audio_message"} & names


@pytest.mark.parametrize("value", ["0", "", "no", "false"])
def test_send_stays_disabled_for_falsey(monkeypatch, value):
    assert "send_message" not in tool_names(load_main(monkeypatch, value))


@pytest.mark.parametrize("value", ["1", "true", "YES"])
def test_send_opt_in(monkeypatch, value):
    assert "send_message" in tool_names(load_main(monkeypatch, value))


def test_bridge_headers_env_then_file(monkeypatch, tmp_path):
    import whatsapp
    f = tmp_path / "bridge-token"; f.write_text("from-file\n")
    monkeypatch.setenv("WHATSAPP_BRIDGE_TOKEN_FILE", str(f))
    monkeypatch.delenv("WHATSAPP_BRIDGE_TOKEN", raising=False)
    assert whatsapp.bridge_headers() == {"X-Bridge-Token": "from-file"}
    monkeypatch.setenv("WHATSAPP_BRIDGE_TOKEN", "from-env")
    assert whatsapp.bridge_headers() == {"X-Bridge-Token": "from-env"}


def test_client_sends_token_header(monkeypatch):
    import whatsapp
    monkeypatch.setenv("WHATSAPP_BRIDGE_TOKEN", "tok")
    seen = {}

    class Resp:
        status_code = 200
        text = ""
        def json(self):
            return {"success": True, "path": "/tmp/x.ogg", "message": "ok"}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, headers=headers)
        return Resp()

    monkeypatch.setattr(whatsapp.requests, "post", fake_post)
    assert whatsapp.download_media("id", "chat") == "/tmp/x.ogg"
    assert seen["headers"]["X-Bridge-Token"] == "tok" and seen["url"].endswith("/download")
    assert whatsapp.send_message("5511", "oi") == (True, "ok")
    assert seen["headers"]["X-Bridge-Token"] == "tok"
