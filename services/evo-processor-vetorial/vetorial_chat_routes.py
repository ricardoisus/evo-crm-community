"""Chamada de modelo (chat completions) com a chave do próprio agente (camada Vetorial).

POST /api/v1/a2a/{agent_id}/vetorial/chat   (JSON)
  {"model": "gpt-5.4-mini", "messages": [...], "response_format": {...}?, "max_completion_tokens": n?}

Para tarefas curtas do CRM ligadas a um canal (ex.: Social Selling do Instagram: triagem do perfil,
mensagem de abertura e desfecho da conversa). O CRM não guarda chave de provedor: usa a do agente
vinculado ao canal, como na transcrição de áudio.

- Autenticação: header X-API-Key do agente (o mesmo do A2A), conferido aqui contra o agent_id.
- Chave: só a chave própria do agente (api_key_id), provedor OpenAI; sem ela → 422.
- Só repassa os campos permitidos (model, messages, response_format, max_completion_tokens,
  reasoning_effort); nada de ferramentas nem streaming.
- Resposta: o JSON da OpenAI (choices[0].message.content); erros em JSON 4xx/5xx.
"""

import os
import re
import uuid
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Body, Depends, Header
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from src.api.vetorial_transcription_routes import resolve_agent_openai_key
from src.config.database import get_db
from src.models.models import Agent
from src.utils.logger import setup_logger

logger = setup_logger(__name__)

router = APIRouter(prefix="/a2a", tags=["vetorial-chat"])

DEFAULT_BASE_URL = "https://api.openai.com/v1"
ALLOWED_FIELDS = ("model", "messages", "response_format", "max_completion_tokens", "reasoning_effort")
MODEL_RE = re.compile(r"^(gpt|o\d)[a-z0-9.\-]*$")
MAX_MESSAGES = 40
MAX_BODY_CHARS = 2_500_000  # imagens em data URL (foto de perfil + grid em baixa resolução)


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code, "message": message})


def sanitize_body(body: Any) -> tuple[Optional[dict], Optional[str]]:
    """Devolve (corpo para a OpenAI, erro)."""
    if not isinstance(body, dict):
        return None, "invalid_body"
    model = str(body.get("model") or "").strip()
    if not MODEL_RE.match(model):
        return None, "invalid_model"
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages or len(messages) > MAX_MESSAGES:
        return None, "invalid_messages"
    if len(str(messages)) > MAX_BODY_CHARS:
        return None, "body_too_large"
    out = {k: body[k] for k in ALLOWED_FIELDS if k in body and body[k] is not None}
    out["model"] = model
    return out, None


async def call_openai_chat(api_key: str, payload: dict) -> httpx.Response:
    base_url = os.getenv("VETORIAL_CHAT_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=10.0)) as client:
        return await client.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
        )


@router.post("/{agent_id}/vetorial/chat")
async def chat_for_agent(
    agent_id: str,
    body: Any = Body(...),
    x_api_key: Optional[str] = Header(None, alias="x-api-key"),
    db: Session = Depends(get_db),
):
    try:
        agent_uuid = uuid.UUID(agent_id)
    except ValueError:
        return _error(400, "invalid_agent_id", "agent_id inválido")

    agent = db.query(Agent).filter(Agent.id == agent_uuid).first()
    if not agent:
        return _error(404, "agent_not_found", "agente não encontrado")

    expected = (agent.config or {}).get("api_key") if isinstance(agent.config, dict) else None
    if not x_api_key or not expected or x_api_key != expected:
        return _error(401, "invalid_api_key", "X-API-Key não corresponde ao agente")

    payload, body_error = sanitize_body(body)
    if body_error:
        return _error(400, body_error, "corpo inválido")

    api_key, key_error = resolve_agent_openai_key(db, agent)
    if key_error:
        logger.warning(f"[vetorial-chat] agent={agent_id} sem chave utilizável: {key_error}")
        return _error(422, key_error, "o agente não tem chave OpenAI própria utilizável")

    try:
        response = await call_openai_chat(api_key, payload)
    except httpx.HTTPError as exc:
        logger.error(f"[vetorial-chat] agent={agent_id} falha de rede: {type(exc).__name__}")
        return _error(502, "provider_unreachable", "falha ao chamar o provedor")

    if response.status_code != 200:
        logger.warning(f"[vetorial-chat] agent={agent_id} provedor {response.status_code}: {response.text[:300]}")
        return _error(502, "provider_error", f"provedor respondeu {response.status_code}")

    data = response.json() or {}
    usage = data.get("usage") or {}
    logger.info(f"[vetorial-chat] agent={agent_id} model={payload['model']} tokens={usage.get('total_tokens')}")
    return data
