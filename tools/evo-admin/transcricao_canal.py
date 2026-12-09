#!/usr/bin/env python3
"""Liga/desliga a transcrição de áudio de UM canal (vínculo canal↔agente nativo) pela API do Evo.

Uso: transcricao_canal.py <inbox_id> <agent_bot_id> true|false [status1,status2]
Reenvia as opções atuais do vínculo: o set_agent_bot redefine allowed_conversation_statuses para
['pending'] quando a chave não vem. Credencial: Private credenciais/Evo/evo.env -> EVO_API_ACCESS_TOKEN.
"""
import json, sys, urllib.request
sys.path.insert(0, "/Users/ricardohenrique/Private")
from private_env import load_private_env
tok = load_private_env("credenciais/Evo/evo.env", keys=["EVO_API_ACCESS_TOKEN"])["EVO_API_ACCESS_TOKEN"]
inbox, bot, val = sys.argv[1], sys.argv[2], sys.argv[3] == "true"
statuses = sys.argv[4].split(",") if len(sys.argv) > 4 else None
base = "https://evo-api.agenciavetorial.com/api/v1/inboxes/" + inbox
h = {"api_access_token": tok, "Content-Type": "application/json", "User-Agent": "evo-admin"}
def get():
    d = json.load(urllib.request.urlopen(urllib.request.Request(base + "/agent_bot", headers=h), timeout=30)).get("data") or {}
    return d.get("agent_bot_inbox") or d.get("configuration") or d
cur = get()
cfg = {k: cur[k] for k in ("allowed_conversation_statuses", "allowed_label_ids", "ignored_label_ids") if k in cur}
if statuses: cfg["allowed_conversation_statuses"] = statuses
cfg["audio_transcription_enabled"] = val
r = urllib.request.Request(base + "/set_agent_bot", method="POST", headers=h,
    data=json.dumps({"agent_bot": bot, "agent_bot_config": cfg}).encode())
print(urllib.request.urlopen(r, timeout=30).status)
print({k: v for k, v in get().items() if k in ("audio_transcription_enabled", "allowed_conversation_statuses", "allowed_label_ids", "ignored_label_ids")})
