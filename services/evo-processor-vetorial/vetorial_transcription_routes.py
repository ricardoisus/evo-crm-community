"""Transcrição de áudio com a chave do próprio agente (camada Vetorial).

POST /api/v1/a2a/{agent_id}/vetorial/transcribe  (multipart: file, language opcional)

- Autenticação: header X-API-Key do agente (o mesmo que o CRM já usa no A2A). O
  EvoAuthMiddleware valida a chave contra o agent_id do caminho; a rota confere de novo.
- Chave do provedor: só a chave cadastrada no agente (`api_key_id`, tabela
  evo_core_api_keys), provedor OpenAI. Sem chave própria do agente → 422 (nada de chave
  global ou alheia).
- Resposta: {"text": "..."}; erros em JSON com status 4xx/5xx. O CRM trata qualquer erro
  como "sem transcrição" e segue como antes.
"""

import os
import uuid
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, File, Form, Header, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from src.config.database import get_db
from src.models.models import Agent, ApiKey
from src.services.apikey_service import get_decrypted_api_key
from src.utils.logger import setup_logger

logger = setup_logger(__name__)

router = APIRouter(prefix="/a2a", tags=["vetorial-transcription"])

MAX_BYTES = 25 * 1024 * 1024  # limite da API de transcrição da OpenAI
DEFAULT_MODEL = "gpt-4o-mini-transcribe"
DEFAULT_BASE_URL = "https://api.openai.com/v1"
SUPPORTED_PROVIDERS = {"openai"}


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code, "message": message})


def resolve_agent_openai_key(db: Session, agent: Agent) -> tuple[Optional[str], Optional[str]]:
    """Devolve (chave, erro). Só aceita a chave própria do agente, de provedor OpenAI."""
    if not getattr(agent, "api_key_id", None):
        return None, "agent_without_api_key"
    record = db.query(ApiKey).filter(ApiKey.id == agent.api_key_id).first()
    if not record or not record.is_active:
        return None, "agent_api_key_inactive"
    if (record.provider or "").strip().lower() not in SUPPORTED_PROVIDERS:
        return None, "unsupported_provider"
    key = get_decrypted_api_key(db, agent.api_key_id)
    if not key:
        return None, "agent_api_key_unreadable"
    return key, None


async def call_openai_transcription(
    api_key: str, filename: str, content_type: str, data: bytes, language: Optional[str]
) -> httpx.Response:
    base_url = os.getenv("VETORIAL_TRANSCRIPTION_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    model = os.getenv("VETORIAL_TRANSCRIPTION_MODEL", DEFAULT_MODEL)
    form = {"model": model}
    if language:
        form["language"] = language
    async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=10.0)) as client:
        return await client.post(
            f"{base_url}/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            data=form,
            files={"file": (filename, data, content_type)},
        )


@router.post("/{agent_id}/vetorial/transcribe")
async def transcribe_for_agent(
    agent_id: str,
    file: UploadFile = File(...),
    language: Optional[str] = Form(None),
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

    api_key, key_error = resolve_agent_openai_key(db, agent)
    if key_error:
        logger.warning(f"[vetorial-transcribe] agent={agent_id} sem chave utilizável: {key_error}")
        return _error(422, key_error, "o agente não tem chave OpenAI própria utilizável")

    data = await file.read(MAX_BYTES + 1)
    if not data:
        return _error(400, "empty_file", "arquivo vazio")
    if len(data) > MAX_BYTES:
        return _error(413, "file_too_large", "áudio acima de 25 MB")

    filename = file.filename or "audio.ogg"
    content_type = file.content_type or "application/octet-stream"
    try:
        response = await call_openai_transcription(api_key, filename, content_type, data, language)
    except httpx.HTTPError as exc:
        logger.error(f"[vetorial-transcribe] agent={agent_id} falha de rede: {type(exc).__name__}")
        return _error(502, "provider_unreachable", "falha ao chamar o provedor")

    if response.status_code != 200:
        logger.warning(
            f"[vetorial-transcribe] agent={agent_id} provedor respondeu {response.status_code}: "
            f"{response.text[:300]}"
        )
        return _error(502, "provider_error", f"provedor respondeu {response.status_code}")

    text = (response.json() or {}).get("text", "").strip()
    logger.info(f"[vetorial-transcribe] agent={agent_id} bytes={len(data)} chars={len(text)}")
    return {"text": text}
