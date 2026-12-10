"""Run inside the processor image:  python tests_vetorial/test_chat_route.py

Confere POST /api/v1/a2a/{agent_id}/vetorial/chat com banco simulado e provedor falso.
"""
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import src.api.vetorial_chat_routes as routes
import src.api.vetorial_transcription_routes as tr

calls = []


class Provider(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("content-length", 0))
        calls.append({"path": self.path, "auth": self.headers.get("authorization"), "body": json.loads(self.rfile.read(n))})
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": "ok"}}], "usage": {"total_tokens": 5}}).encode())

    def log_message(self, *a):
        pass


class FakeQuery:
    def __init__(self, obj):
        self.obj = obj

    def filter(self, *a, **k):
        return self

    def first(self):
        return self.obj


class FakeDB:
    def __init__(self, agent, key_record):
        self.agent, self.key_record = agent, key_record

    def query(self, model):
        return FakeQuery(self.agent if model is routes.Agent else self.key_record)


AGENT_ID, KEY_ID = uuid.uuid4(), uuid.uuid4()


def make_app(agent, key_record):
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_db] = lambda: FakeDB(agent, key_record)
    return app


def main():
    import os
    from fastapi.testclient import TestClient

    srv = HTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ["VETORIAL_CHAT_BASE_URL"] = f"http://127.0.0.1:{srv.server_port}/v1"
    tr.get_decrypted_api_key = lambda db, key_id: "sk-agente-incon"

    agent = SimpleNamespace(id=AGENT_ID, api_key_id=KEY_ID, config={"api_key": "bot-key"}, name="Incon")
    key = SimpleNamespace(id=KEY_ID, provider="openai", is_active=True)
    url = f"/api/v1/a2a/{AGENT_ID}/vetorial/chat"
    body = {"model": "gpt-5.4-mini", "messages": [{"role": "user", "content": "oi"}],
            "response_format": {"type": "json_object"}, "tools": [{"x": 1}], "stream": True}
    client = TestClient(make_app(agent, key))

    r = client.post(url, json=body, headers={"x-api-key": "bot-key"})
    assert r.status_code == 200, r.text
    assert r.json()["choices"][0]["message"]["content"] == "ok"
    sent = calls[-1]
    assert sent["path"] == "/v1/chat/completions" and sent["auth"] == "Bearer sk-agente-incon"
    assert "tools" not in sent["body"] and "stream" not in sent["body"] and sent["body"]["response_format"]

    n = len(calls)
    assert client.post(url, json=body, headers={"x-api-key": "outra"}).status_code == 401
    r = client.post(url, json={**body, "model": "rm -rf"}, headers={"x-api-key": "bot-key"})
    assert r.status_code == 400 and r.json()["error"] == "invalid_model"
    r = client.post(url, json={**body, "messages": []}, headers={"x-api-key": "bot-key"})
    assert r.status_code == 400 and r.json()["error"] == "invalid_messages"
    no_key = SimpleNamespace(id=AGENT_ID, api_key_id=None, config={"api_key": "bot-key"}, name="X")
    r = TestClient(make_app(no_key, None)).post(url, json=body, headers={"x-api-key": "bot-key"})
    assert r.status_code == 422 and r.json()["error"] == "agent_without_api_key"
    assert len(calls) == n

    main_src = open("/app/src/main.py", encoding="utf-8").read()
    assert "app.include_router(_vetorial_chat_routes.router, prefix=API_PREFIX)" in main_src
    print("OK chat route")


if __name__ == "__main__":
    main()
