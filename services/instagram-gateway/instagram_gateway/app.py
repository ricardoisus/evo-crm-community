"""Camada HTTP do instagram-gateway: autenticação, fila de uma ação, bloqueio persistente e idempotência.

Não conhece seletores nem Playwright: fala só com a porta `BrowserPort`.
Serviço "burro": não guarda fila de abordagem, não decide quem abordar, não tem horário. Isso é da Evo.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import re
import time
from dataclasses import asdict
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from .config import Settings
from .port import (
    AUTO_LIBERAVEIS,
    MOTIVO_CONTA_DIVERGENTE,
    MOTIVO_CONTA_NAO_CONFIRMADA,
    MOTIVO_LOGIN,
    BrowserPort,
    BrowserUnavailable,
    ProfileNotFound,
    SessionBlocked,
    ThreadNotFound,
)
from .store import Store, now_iso, text_hash

log = logging.getLogger("instagram_gateway")

USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
THREAD_KEY_RE = re.compile(r"^\d{1,40}$")
THREADS_MAX = 2000
HISTORY_MAX = 200
MAX_TEXT = 1000  # limite do Direct


class ApiError(Exception):
    def __init__(self, status: int, erro: str, **extra: Any):
        self.status = status
        self.body = {"erro": erro, **{k: v for k, v in extra.items() if v is not None}}


class MessageIn(BaseModel):
    username: str = Field(min_length=1, max_length=31)
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    idempotency_key: str = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        v = v.strip().lstrip("@")
        if not USERNAME_RE.match(v):
            raise ValueError("username inválido")
        return v.lower()

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("texto vazio")
        return v


class BearerAuth:
    """Middleware ASGI: toda requisição sem o Bearer correto recebe 401, inclusive rotas inexistentes."""

    def __init__(self, app, token: str):
        self.app = app
        self._expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        given = b""
        for name, value in scope.get("headers", []):
            if name == b"authorization":
                given = value
                break
        if not hmac.compare_digest(given, self._expected):
            response = JSONResponse({"erro": "nao_autorizado"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
            return await response(scope, receive, send)
        return await self.app(scope, receive, send)


class Gateway:
    def __init__(self, settings: Settings, browser: BrowserPort, store: Store, clock: Callable[[], float] = time.monotonic):
        self.settings = settings
        self.browser = browser
        self.store = store
        self.clock = clock
        self.lock = asyncio.Lock()
        self._last_check: float | None = None

    # ---- utilidades ---------------------------------------------------------------------------------------------
    def status_payload(self) -> dict[str, Any]:
        row = self.store.session()
        payload: dict[str, Any] = {
            "session": row.session,
            "account": self.settings.account,
            "ds_user_id": row.ds_user_id,
            "busy": self.lock.locked(),
            "checked_at": row.checked_at,
        }
        if row.motivo:
            payload["motivo"] = row.motivo
        if row.blocked_at:
            payload["blocked_at"] = row.blocked_at
        return payload

    def blocked_error(self) -> ApiError:
        row = self.store.session()
        return ApiError(423, "sessao_bloqueada", session=row.session, motivo=row.motivo)

    async def exclusive(self, fn: Callable[[], Awaitable[Any]]) -> Any:
        """Uma ação por vez. Ocupado → 409. A ação roda protegida: se a Evo desistir (timeout), ela termina e
        grava o resultado; a fila só libera ao fim."""
        if self.lock.locked():
            raise ApiError(409, "ocupado")
        await self.lock.acquire()

        async def run():
            try:
                return await fn()
            finally:
                self.lock.release()

        return await asyncio.shield(asyncio.ensure_future(run()))

    async def light_check(self, force_release: bool = False) -> None:
        try:
            chk = await self.browser.check_session()
        except SessionBlocked as e:
            log.warning("checagem: sessão bloqueada motivo=%s", e.motivo)
            self.store.mark_blocked(e.motivo)
        except BrowserUnavailable as e:
            raise ApiError(503, e.code)
        else:
            if not chk.logged_in or not chk.ds_user_id:
                self.store.mark_blocked(MOTIVO_LOGIN)
                self._last_check = self.clock()
                return
            identity = self._identity(chk.username, chk.ds_user_id)
            if identity != "ok":
                log.warning("checagem: identidade da conta %s", identity)
                self.store.mark_blocked(identity)
            else:
                row = self.store.session()
                if row.session == "ok" or force_release or row.motivo in AUTO_LIBERAVEIS:
                    if row.session != "ok":
                        log.info("checagem: sessão confirmada, bloqueio anterior=%s liberado", row.motivo)
                    self.store.mark_ok(chk.ds_user_id)
        self._last_check = self.clock()

    def _identity(self, username: str | None, ds_user_id: str) -> str:
        """'ok' só se a conta aberta for comprovadamente IG_GATEWAY_ACCOUNT: pelo nome mostrado na página, ou (sem
        nome) pelo ds_user_id igual ao gravado quando o nome foi conferido. Senão, o motivo do bloqueio."""
        row = self.store.session()
        known = row.ds_user_id if row.user_id_validated else None
        if username:
            if username.lower() != self.settings.account.lower():
                return MOTIVO_CONTA_DIVERGENTE
            return "ok"
        if known is None:
            return MOTIVO_CONTA_NAO_CONFIRMADA
        return "ok" if known == ds_user_id else MOTIVO_CONTA_DIVERGENTE

    def _fresh(self) -> bool:
        return self._last_check is not None and self.clock() - self._last_check < self.settings.status_cache_seconds

    async def guarded(self, fn: Callable[[], Awaitable[Any]]) -> Any:
        """Ação no Instagram: exige sessão ok, converte bloqueio detectado em 423 persistente."""

        async def run():
            if self.store.session().session != "ok":
                raise self.blocked_error()
            try:
                return await fn()
            except SessionBlocked as e:
                log.warning("ação interrompida: sessão bloqueada motivo=%s", e.motivo)
                self.store.mark_blocked(e.motivo)
                raise self.blocked_error()
            except BrowserUnavailable as e:
                raise ApiError(503, e.code)

        return await self.exclusive(run)

    # ---- rotas --------------------------------------------------------------------------------------------------
    async def status(self) -> dict[str, Any]:
        if not self._fresh() and not self.lock.locked():
            await self.exclusive(self.light_check)
        return self.status_payload()

    async def confirm(self) -> dict[str, Any]:
        await self.exclusive(lambda: self.light_check(force_release=True))
        return self.status_payload()

    async def followers(self) -> dict[str, Any]:
        async def run():
            ds_user_id = self.store.session().ds_user_id
            if not ds_user_id:
                raise ApiError(503, "ds_user_id_desconhecido")
            res = await self.browser.list_followers(ds_user_id)
            items = res.items
            log.info("seguidores lidos: %d (completo=%s%s)", len(items), res.complete,
                     f", motivo={res.motivo}" if res.motivo else "")
            body: dict[str, Any] = {"count": len(items), "complete": bool(res.complete),
                                    "followers": [asdict(f) for f in items], "read_at": now_iso()}
            if not res.complete:
                body["motivo"] = res.motivo or "leitura_incompleta"
            return body

        return await self.guarded(run)

    async def profile(self, username: str) -> dict[str, Any]:
        async def run():
            try:
                data = await self.browser.read_profile(username)
            except ProfileNotFound:
                raise ApiError(404, "perfil_nao_encontrado")
            return {**data, "read_at": now_iso()}

        return await self.guarded(run)

    async def threads(self, max_threads: int) -> dict[str, Any]:
        async def run():
            res = await self.browser.list_threads(max_threads)
            body: dict[str, Any] = {"count": len(res.items), "complete": bool(res.complete),
                                    "threads": [asdict(t) for t in res.items], "read_at": now_iso()}
            if not res.complete:
                body["motivo"] = res.motivo or "leitura_incompleta"
            return body

        return await self.guarded(run)

    async def thread(self, username: str, thread_key: str | None, limit: int) -> dict[str, Any]:
        async def run():
            try:
                h = await self.browser.read_thread(username, thread_key, limit)
            except ThreadNotFound:
                raise ApiError(404, "conversa_nao_encontrada")
            msgs = [{k: v for k, v in asdict(m).items() if k != "timestamp_ms"} for m in h.messages]
            return {"username": h.username, "thread_key": h.thread_key, "count": len(msgs), "complete": h.complete,
                    "opened": h.opened, "messages": msgs, "read_at": now_iso()}

        return await self.guarded(run)

    async def send(self, msg: MessageIn) -> tuple[dict[str, Any], bool]:
        """Retorna (resposta, é_repetição)."""
        key, sha = msg.idempotency_key, text_hash(msg.text)
        existing = self.store.message(key)
        if existing:
            if existing.username != msg.username or existing.text_sha256 != sha:
                raise ApiError(422, "idempotency_key_reutilizada")
            if existing.phase == "concluido":
                return existing.response or {}, True
            if existing.phase == "enviando":
                if self.lock.locked():
                    raise ApiError(409, "ocupado")  # o envio original ainda está em curso
                # processo caiu depois do clique: nunca reenviar
                resp = {"status": "incerto", "motivo": "interrompido"}
                self.store.finish_message(key, resp)
                log.warning("mensagem key=%s: envio interrompido encontrado, marcado incerto", key)
                return resp, True

        async def run():
            again = self.store.message(key)  # reconfere dentro da fila
            if again and again.phase == "concluido":
                return again.response or {}, True
            if again:
                self.store.forget_message(key)  # sobra de 'preparando': nada foi enviado
            self.store.begin_message(key, msg.username, sha)
            sending = False

            async def before_send():
                nonlocal sending
                self.store.mark_sending(key)
                sending = True

            try:
                result = await self.browser.send_message(msg.username, msg.text, before_send)
            except SessionBlocked as e:
                self.store.mark_blocked(e.motivo)
                if sending:
                    resp = {"status": "incerto", "motivo": "bloqueio_apos_envio"}
                    self.store.finish_message(key, resp)
                    log.warning("mensagem key=%s: incerto (bloqueio após envio, motivo=%s)", key, e.motivo)
                    return resp, False
                self.store.forget_message(key)
                log.warning("mensagem key=%s: não enviada, sessão bloqueada motivo=%s", key, e.motivo)
                raise self.blocked_error()
            except Exception as e:  # noqa: BLE001 - qualquer falha técnica vira resultado, nunca reenvio
                code = e.code if isinstance(e, BrowserUnavailable) else "erro_navegador"
                if sending:
                    resp = {"status": "incerto", "motivo": "envio_nao_confirmado"}
                    self.store.finish_message(key, resp)
                    log.warning("mensagem key=%s: incerto (%s)", key, type(e).__name__)
                    return resp, False
                self.store.forget_message(key)
                log.warning("mensagem key=%s: não enviada (%s)", key, code)
                return {"status": "nao_enviado", "motivo": code}, False

            status = result.status
            if status == "nao_enviado" and sending:
                status = "incerto"  # depois do gesto de envio nunca afirmamos que não saiu
            resp: dict[str, Any] = {"status": status}
            if result.thread_id:
                resp["thread_id"] = result.thread_id
            if result.motivo or status == "incerto":
                resp["motivo"] = result.motivo or "envio_nao_confirmado"
            if status == "nao_enviado":
                self.store.forget_message(key)
            else:
                self.store.finish_message(key, resp)
            log.info("mensagem key=%s: %s", key, status)
            return resp, False

        async def guarded_run():
            if self.store.session().session != "ok":
                raise self.blocked_error()
            return await run()

        return await self.exclusive(guarded_run)


def create_app(settings: Settings, browser: BrowserPort, store: Store | None = None,
               clock: Callable[[], float] = time.monotonic) -> FastAPI:
    store = store or Store(settings.db_path)
    gw = Gateway(settings, browser, store, clock)
    app = FastAPI(title="instagram-gateway", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.gateway = gw

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError):
        return JSONResponse(exc.body, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        # Nunca ecoar o corpo: ele contém o texto da mensagem.
        campos = sorted({".".join(str(p) for p in err.get("loc", ())[1:]) for err in exc.errors()})
        return JSONResponse({"erro": "requisicao_invalida", "campos": campos}, status_code=422)

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception):
        log.error("erro inesperado: %s", type(exc).__name__)
        return JSONResponse({"erro": "erro_interno"}, status_code=500)

    @app.middleware("http")
    async def _access_log(request: Request, call_next):
        started = time.monotonic()
        response = await call_next(request)
        route = request.scope.get("route")
        path = getattr(route, "path", "?")  # modelo da rota: sem username
        log.info("%s %s -> %d (%.1fs)", request.method, path, response.status_code, time.monotonic() - started)
        return response

    @app.get("/status")
    async def get_status():
        return await gw.status()

    @app.post("/session/confirm")
    async def post_confirm():
        return await gw.confirm()

    @app.get("/followers")
    async def get_followers():
        return await gw.followers()

    @app.get("/profiles/{username}")
    async def get_profile(username: str = Path(min_length=1, max_length=31)):
        username = username.lstrip("@")
        if not USERNAME_RE.match(username):
            raise ApiError(422, "requisicao_invalida", campos=["username"])
        return await gw.profile(username.lower())

    @app.get("/threads")
    async def get_threads(max: int = Query(1000, ge=1, le=THREADS_MAX)):  # noqa: A002 - nome do parâmetro na URL
        return await gw.threads(max)

    @app.get("/threads/{username}")
    async def get_thread(username: str = Path(min_length=1, max_length=31),
                         limit: int = Query(50, ge=1, le=HISTORY_MAX), thread_key: str | None = Query(None)):
        username = username.lstrip("@")
        if not USERNAME_RE.match(username):
            raise ApiError(422, "requisicao_invalida", campos=["username"])
        if thread_key is not None and not THREAD_KEY_RE.match(thread_key):
            raise ApiError(422, "requisicao_invalida", campos=["thread_key"])
        return await gw.thread(username.lower(), thread_key, limit)

    @app.post("/messages")
    async def post_message(msg: MessageIn):
        resp, replay = await gw.send(msg)
        return JSONResponse(resp, headers={"Idempotent-Replayed": "true" if replay else "false"})

    app.add_middleware(BearerAuth, token=settings.token)
    return app
