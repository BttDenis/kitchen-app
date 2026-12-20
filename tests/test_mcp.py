import json

import pytest
from starlette.testclient import TestClient

TOKEN = "t" * 40
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    # session manager MCP запускается один раз на процесс — один клиент на модуль
    import os

    from app import db
    old_path, old_token = db.DB_PATH, os.environ.get("KITCHEN_MCP_TOKEN")
    db.DB_PATH = tmp_path_factory.mktemp("mcp") / "test.db"
    os.environ["KITCHEN_MCP_TOKEN"] = TOKEN
    from app.main import app
    with TestClient(app) as c:
        yield c
    db.DB_PATH = old_path
    if old_token is None:
        os.environ.pop("KITCHEN_MCP_TOKEN", None)
    else:
        os.environ["KITCHEN_MCP_TOKEN"] = old_token


def rpc(client, url, method, params=None, headers=None, id_=1):
    body = {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}
    return client.post(url, content=json.dumps(body), headers={**HEADERS, **(headers or {})})


INIT = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_rejects_without_token(client):
    assert rpc(client, "/mcp/", "initialize", INIT).status_code == 404
    assert rpc(client, "/mcp/wrongtoken/", "initialize", INIT).status_code == 404
    assert rpc(client, "/mcp", "initialize", INIT, {"Authorization": "Bearer nope"}).status_code == 404


@pytest.mark.parametrize("url,hdr", [(f"/mcp/{TOKEN}/", {}), (f"/mcp/{TOKEN}", {}),
                                     ("/mcp", {"Authorization": f"Bearer {TOKEN}"})])
def test_initialize_and_tools(client, url, hdr):
    r = rpc(client, url, "initialize", INIT, hdr)
    assert r.status_code == 200, r.text
    assert r.json()["result"]["serverInfo"]["name"] == "kitchen"
    r = rpc(client, url, "tools/list", {}, hdr, id_=2)
    names = {t["name"] for t in r.json()["result"]["tools"]}
    assert {"get_stock", "add_purchase", "mark_cooked", "undo_event", "get_shopping_list",
            "get_nutrition", "recent_events"} <= names
    assert len(names) == 33


def test_tool_call_roundtrip(client):
    url = f"/mcp/{TOKEN}/"
    r = rpc(client, url, "tools/call", {"name": "add_purchase", "arguments": {
        "store": "rewe", "date": "2026-12-20", "lines": [{"name": "Яйца", "qty": 10, "unit": "шт"}]}})
    assert r.status_code == 200, r.text
    r = rpc(client, url, "tools/call", {"name": "search_products", "arguments": {"q": "яйц"}})
    text = r.json()["result"]["content"][0]["text"]
    assert "Яйца" in text and "10" in text
