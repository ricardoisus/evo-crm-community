"""Run inside the processor image:  python tests/test_transcription_route.py

Sobe a app real (src.main) com banco/serviços simulados e confere a rota
POST /api/v1/a2a/{agent_id}/vetorial/transcribe chamando um provedor falso.
"""
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import src.api.vetorial_transcription_routes as routes

calls = []


class Provider(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("content-length", 0))
        body = self.rfile.read(n)
        calls.append({"path": self.path, "auth": self.headers.get("authorization"), "body": body})
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"text": " Eu trabalho com consignação de semijoia. "}).encode())

    def log_message(self, *a):
        pass


def _provider():
    srv = HTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


AGENT_ID = uuid.uuid4()
KEY_ID = uuid.uuid4()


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


def make_app(agent, key_record):
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_db] = lambda: FakeDB(agent, key_record)
    return app


def main():
    import os
    from fastapi.testclient import TestClient

    srv = _provider()
    os.environ["VETORIAL_TRANSCRIPTION_BASE_URL"] = f"http://127.0.0.1:{srv.server_port}/v1"
    routes.get_decrypted_api_key = lambda db, key_id: "sk-agente-incon"

    agent = SimpleNamespace(id=AGENT_ID, api_key_id=KEY_ID, config={"api_key": "bot-key"}, name="Incon")
    key = SimpleNamespace(id=KEY_ID, provider="openai", is_active=True)
    url = f"/api/v1/a2a/{AGENT_ID}/vetorial/transcribe"
    audio = {"file": ("audio.mp4", b"\x00\x01fake-audio", "audio/mp4")}

    client = TestClient(make_app(agent, key))
    r = client.post(url, files=audio, data={"language": "pt"}, headers={"x-api-key": "bot-key"})
    assert r.status_code == 200, r.text
    assert r.json() == {"text": "Eu trabalho com consignação de semijoia."}, r.json()
    assert calls[-1]["path"] == "/v1/audio/transcriptions"
    assert calls[-1]["auth"] == "Bearer sk-agente-incon"
    assert b"gpt-4o-mini-transcribe" in calls[-1]["body"] and b'name="language"' in calls[-1]["body"]

    # chave do bot errada
    n = len(calls)
    r = client.post(url, files=audio, headers={"x-api-key": "outra"})
    assert r.status_code == 401 and len(calls) == n

    # agente sem chave própria -> 422, sem chamar provedor
    no_key = SimpleNamespace(id=AGENT_ID, api_key_id=None, config={"api_key": "bot-key"}, name="X")
    r = TestClient(make_app(no_key, None)).post(url, files=audio, headers={"x-api-key": "bot-key"})
    assert r.status_code == 422 and r.json()["error"] == "agent_without_api_key" and len(calls) == n

    # chave de outro provedor -> 422
    other = SimpleNamespace(id=KEY_ID, provider="anthropic", is_active=True)
    r = TestClient(make_app(agent, other)).post(url, files=audio, headers={"x-api-key": "bot-key"})
    assert r.status_code == 422 and r.json()["error"] == "unsupported_provider" and len(calls) == n

    # o main.py da imagem registra a rota (importar src.main exige banco real)
    main_src = open("/app/src/main.py", encoding="utf-8").read()
    assert "app.include_router(_vetorial_transcription_routes.router, prefix=API_PREFIX)" in main_src
    assert [r.path for r in routes.router.routes] == ["/a2a/{agent_id}/vetorial/transcribe"]
    print("OK transcription route")


if __name__ == "__main__":
    main()
