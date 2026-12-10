"""Implementação real da porta: Chromium com perfil persistente (headful sob Xvfb em produção).

Seletores e endpoints vêm de `selectors.py` (ajustar na fase 0). Nunca registra texto de mensagem, cookies ou
cabeçalhos. Ricardo usa a mesma janela pela tela remota (noVNC); o gateway trabalha numa aba própria.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from . import selectors as S
from .config import Settings
from .pace import Pacer, typing_plan
from .port import (
    MOTIVO_LOGIN,
    BrowserUnavailable,
    Follower,
    ProfileNotFound,
    SendResult,
    SessionBlocked,
    SessionCheck,
)

log = logging.getLogger("instagram_gateway.browser")

MAX_GRID = 9
MAX_IMAGE_BYTES = 1_500_000
MEDIA_TYPES = {"GraphImage": "IMAGE", "GraphVideo": "VIDEO", "GraphSidecar": "CAROUSEL_ALBUM"}

_FETCH_JS = """
async ([url, appId, csrf]) => {
  const r = await fetch(url, {credentials: 'include', headers: {
    'X-IG-App-ID': appId, 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': csrf || '', 'Accept': 'application/json'}});
  return {status: r.status, url: r.url, body: await r.text()};
}
"""

_SENT_JS = """
([snippet, bubbleSel]) => Array.from(document.querySelectorAll(bubbleSel)).some(
  el => !el.closest('[contenteditable="true"]') && (el.innerText || '').includes(snippet))
"""


class PlaywrightBrowser:
    def __init__(self, settings: Settings, pacer: Pacer | None = None):
        self.settings = settings
        self.base = settings.base_url.rstrip("/")
        self.pacer = pacer or (Pacer.off() if settings.pace == "off" else Pacer())
        self._pw = None
        self._ctx = None
        self._page = None

    # ---- ciclo de vida ------------------------------------------------------------------------------------------
    async def _context(self):
        if self._ctx is not None:
            try:
                await self._ctx.cookies()  # chamada barata: falha se o navegador foi fechado/travou
                return self._ctx
            except Exception:  # noqa: BLE001 - navegador fechado/travado: recria
                self._ctx = None
                self._page = None
        try:
            from playwright.async_api import async_playwright

            if self._pw is None:
                self._pw = await async_playwright().start()
            self.settings.browser_profile_dir.mkdir(parents=True, exist_ok=True)
            self._ctx = await self._pw.chromium.launch_persistent_context(
                str(self.settings.browser_profile_dir),
                headless=self.settings.headless,
                locale="pt-BR",
                timezone_id="America/Sao_Paulo",
                no_viewport=True,  # a página ocupa a janela, como um navegador comum
                args=["--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check",
                      "--window-position=0,0", "--window-size=1280,900"],  # cabe na tela Xvfb 1280x900
            )
            self._ctx.set_default_timeout(20_000)
        except Exception as e:  # noqa: BLE001
            log.error("navegador não iniciou: %s", type(e).__name__)
            raise BrowserUnavailable("navegador_indisponivel") from e
        return self._ctx

    async def _work_page(self):
        ctx = await self._context()
        if self._page is None or self._page.is_closed():
            self._page = await ctx.new_page()
        return self._page

    async def close(self) -> None:
        try:
            if self._ctx is not None:
                await self._ctx.close()
        finally:
            self._ctx = None
            self._page = None
            if self._pw is not None:
                await self._pw.stop()
                self._pw = None

    # ---- auxiliares ---------------------------------------------------------------------------------------------
    async def _cookies(self) -> dict[str, str]:
        ctx = await self._context()
        return {c["name"]: c["value"] for c in await ctx.cookies(self.base)}

    async def _goto(self, page, path: str) -> None:
        try:
            await page.goto(self.base + path, wait_until="domcontentloaded")
        except Exception as e:  # noqa: BLE001
            raise BrowserUnavailable("navegacao_falhou") from e
        await self.pacer.between_actions()
        await self._detect_page_block(page)

    async def _detect_page_block(self, page) -> None:
        url = page.url
        path = url[len(self.base):] if url.startswith(self.base) else url
        if any(part in path for part in S.CHECKPOINT_URL_PARTS):
            raise SessionBlocked("checkpoint")
        if any(part in path for part in S.LOGIN_URL_PARTS):
            raise SessionBlocked(MOTIVO_LOGIN)
        try:
            texts = await page.locator(S.BLOCK_SCOPE).all_inner_texts()
        except Exception:  # noqa: BLE001
            texts = []
        lowered = " ".join(texts).lower()
        for motivo, needles in S.BLOCK_TEXTS.items():
            if any(n in lowered for n in needles):
                raise SessionBlocked(motivo)

    async def _api_get(self, page, path: str) -> dict[str, Any]:
        csrf = (await self._cookies()).get(S.COOKIE_CSRF, "")
        try:
            res = await page.evaluate(_FETCH_JS, [self.base + path, S.WEB_APP_ID, csrf])
        except Exception as e:  # noqa: BLE001
            raise BrowserUnavailable("api_falhou") from e
        status, final_url, body = res["status"], res["url"], res["body"]
        if any(part in final_url for part in S.LOGIN_URL_PARTS):
            raise SessionBlocked(MOTIVO_LOGIN)
        if any(part in final_url for part in S.CHECKPOINT_URL_PARTS):
            raise SessionBlocked("checkpoint")
        try:
            data = json.loads(body) if body else {}
        except ValueError:
            data = None
        if isinstance(data, dict):
            for field in ("message", "error_type"):
                motivo = S.API_BLOCK_MESSAGES.get(str(data.get(field, "")).strip().lower())
                if motivo:
                    raise SessionBlocked(motivo)
            if data.get("spam") is True:
                raise SessionBlocked("limite_de_acao")
        if status == 429:
            raise SessionBlocked("limite_de_acao")
        if status == 401:
            raise SessionBlocked(MOTIVO_LOGIN)
        if status == 404:
            raise ProfileNotFound()
        if status >= 400 or not isinstance(data, dict):
            raise BrowserUnavailable(f"api_http_{status}")
        return data

    async def _image_data_url(self, url: str | None) -> str | None:
        if not url:
            return None
        try:
            ctx = await self._context()
            res = await ctx.request.get(url, timeout=15_000)
            if not res.ok:
                return None
            body = await res.body()
            if len(body) > MAX_IMAGE_BYTES:
                return None
            ctype = (res.headers.get("content-type") or "image/jpeg").split(";")[0]
            return f"data:{ctype};base64,{base64.b64encode(body).decode()}"
        except Exception:  # noqa: BLE001 - imagem é opcional
            return None

    async def _first_visible(self, page, candidates: tuple[str, ...], timeout_s: float = 10.0):
        deadline = time.monotonic() + timeout_s
        while True:
            for sel in candidates:
                loc = page.locator(sel).first
                try:
                    if await loc.count() and await loc.is_visible():
                        return loc
                except Exception:  # noqa: BLE001
                    pass
            if time.monotonic() >= deadline:
                return None
            await asyncio.sleep(0.25)

    async def _human_click(self, page, loc) -> None:
        await loc.scroll_into_view_if_needed(timeout=8_000)
        box = await loc.bounding_box()
        if box:
            x = box["x"] + box["width"] * self.pacer.rng.uniform(0.3, 0.7)
            y = box["y"] + box["height"] * self.pacer.rng.uniform(0.3, 0.7)
            await page.mouse.move(x, y, steps=self.pacer.rng.randint(5, 15))
        await self.pacer.between_actions()
        await loc.click(delay=self.pacer.rng.randint(40, 140) if self.pacer.enabled else 0, timeout=8_000)

    async def _type_human(self, page, text: str) -> None:
        for kind, value in typing_plan(text):
            if kind == "press":
                await page.keyboard.press(value)
            else:
                await page.keyboard.type(value)
            await self.pacer.after_key(value if kind == "type" else "\n")

    # ---- porta --------------------------------------------------------------------------------------------------
    async def check_session(self) -> SessionCheck:
        page = await self._work_page()
        await self._goto(page, S.HOME_PATH)
        cookies = await self._cookies()
        ds_user_id = cookies.get(S.COOKIE_USER_ID)
        if not ds_user_id or not cookies.get(S.COOKIE_SESSION):
            return SessionCheck(logged_in=False)
        if await page.locator(S.LOGIN_FORM).count():
            return SessionCheck(logged_in=False)
        username = None
        try:
            info = await self._api_get(page, S.API_USER_INFO.format(user_id=ds_user_id))
            username = (info.get("user") or {}).get("username")
        except (BrowserUnavailable, ProfileNotFound):
            pass  # checagem leve: sem o nome, segue com o cookie
        return SessionCheck(logged_in=True, ds_user_id=ds_user_id, username=username)

    async def list_followers(self, ds_user_id: str) -> list[Follower]:
        page = await self._work_page()
        await self._goto(page, S.PROFILE_PATH.format(username=self.settings.account))
        out: list[Follower] = []
        seen: set[str] = set()
        max_id: str | None = None
        while True:
            path = S.API_FOLLOWERS.format(user_id=ds_user_id, count=S.FOLLOWERS_PAGE_SIZE)
            if max_id:
                path += f"&max_id={max_id}"
            try:
                data = await self._api_get(page, path)
            except ProfileNotFound as e:
                raise BrowserUnavailable("seguidores_indisponiveis") from e
            for u in data.get("users") or []:
                name = str(u.get("username") or "").lower()
                if name and name not in seen:
                    seen.add(name)
                    out.append(Follower(username=name, full_name=u.get("full_name") or "",
                                        is_private=bool(u.get("is_private")), profile_pic_url=u.get("profile_pic_url")))
            max_id = data.get("next_max_id")
            if not max_id or len(out) >= self.settings.followers_max:
                break
            await self.pacer.between_pages()
        return out

    async def read_profile(self, username: str) -> dict[str, Any]:
        page = await self._work_page()
        await self._goto(page, S.PROFILE_PATH.format(username=username))
        data = await self._api_get(page, S.API_PROFILE.format(username=username))
        user = (data.get("data") or {}).get("user")
        if not user:
            raise ProfileNotFound()
        timeline = user.get("edge_owner_to_timeline_media") or {}
        media = []
        for edge in (timeline.get("edges") or [])[:MAX_GRID]:
            node = edge.get("node") or {}
            captions = ((node.get("edge_media_to_caption") or {}).get("edges") or [])
            caption = ((captions[0].get("node") or {}).get("text") if captions else "") or ""
            ts = node.get("taken_at_timestamp")
            media.append({
                "caption": caption,
                "media_type": MEDIA_TYPES.get(node.get("__typename"), "VIDEO" if node.get("is_video") else "IMAGE"),
                "timestamp": datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000") if ts else None,
                # Sempre imagem (vídeo → capa), como data URL: a CDN do Instagram expira e bloqueia o provedor.
                "media_url": await self._image_data_url(node.get("display_url") or node.get("thumbnail_src")),
            })
        return {
            "username": user.get("username") or username,
            "name": user.get("full_name") or "",
            "biography": user.get("biography") or "",
            "website": user.get("external_url"),
            "followers_count": (user.get("edge_followed_by") or {}).get("count"),
            "follows_count": (user.get("edge_follow") or {}).get("count"),
            "media_count": timeline.get("count"),
            "is_private": bool(user.get("is_private")),
            "is_business": bool(user.get("is_business_account")),
            "category": user.get("category_name"),
            "profile_picture_url": await self._image_data_url(user.get("profile_pic_url_hd") or user.get("profile_pic_url")),
            "media": {"data": media},
        }

    async def send_message(self, username: str, text: str, before_send: Callable[[], Awaitable[None]]) -> SendResult:
        page = await self._work_page()
        await self._goto(page, S.INBOX_PATH)

        button = await self._first_visible(page, S.NEW_MESSAGE_BUTTON)
        if button is None:
            raise BrowserUnavailable("botao_nova_mensagem_ausente")
        await self._human_click(page, button)

        search = await self._first_visible(page, S.SEARCH_INPUT)
        if search is None:
            raise BrowserUnavailable("busca_ausente")
        await self._human_click(page, search)
        await self._type_human(page, username)
        await self.pacer.between_actions()

        await asyncio.sleep(0.8)  # a lista de resultados se redesenha a cada tecla; espera assentar
        if not await self._click_result(page, username):
            await self._detect_page_block(page)
            return SendResult(status="nao_enviado", motivo="usuario_nao_encontrado")

        chat = await self._first_visible(page, S.CHAT_BUTTON)
        if chat is None:
            raise BrowserUnavailable("botao_conversar_ausente")
        await self._human_click(page, chat)

        composer = await self._first_visible(page, S.COMPOSER, timeout_s=20.0)
        await self._detect_page_block(page)
        if composer is None:
            raise BrowserUnavailable("campo_mensagem_ausente")
        await self._human_click(page, composer)
        await self._type_human(page, text)
        await self.pacer.between_actions()
        await self._detect_page_block(page)

        # Ponto sem volta: a partir daqui um reenvio é proibido (gravado antes do Enter).
        await before_send()
        await page.keyboard.press("Enter")
        return await self._confirm_sent(page, text)

    async def _click_result(self, page, username: str) -> bool:
        """Clica no resultado com o username exato. A lista pode se redesenhar durante o clique: tenta de novo."""
        for _ in range(3):
            result = await self._pick_result(page, username)
            if result is None:
                return False
            try:
                await self._human_click(page, result)
                return True
            except Exception:  # noqa: BLE001 - elemento substituído no meio do clique
                await asyncio.sleep(0.5)
        return False

    async def _pick_result(self, page, username: str):
        dialog = page.locator(S.DIALOG).first
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            loc = dialog.get_by_text(username, exact=True).first
            try:
                if await loc.count() and await loc.is_visible():
                    return loc
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(0.3)
        return None

    async def _confirm_sent(self, page, text: str) -> SendResult:
        lines = [ln.strip() for ln in text.replace("\r", "\n").split("\n") if ln.strip()]
        snippet = lines[-1][:60] if lines else text[:60]
        deadline = time.monotonic() + S.SEND_CONFIRM_TIMEOUT_S
        while time.monotonic() < deadline:
            await asyncio.sleep(0.5)
            await self._detect_page_block(page)  # bloqueio aqui vira "incerto" na camada HTTP
            body = (await page.locator("body").inner_text()).lower()
            if any(t in body for t in S.SEND_FAILURE_TEXTS):
                return SendResult(status="incerto", motivo="falha_exibida", thread_id=self._thread_id(page))
            if await page.evaluate(_SENT_JS, [snippet, S.SENT_BUBBLE]):
                return SendResult(status="enviado", thread_id=self._thread_id(page))
        return SendResult(status="incerto", motivo="envio_nao_confirmado", thread_id=self._thread_id(page))

    @staticmethod
    def _thread_id(page) -> str | None:
        m = re.search(S.THREAD_URL_RE, page.url)
        return m.group(1) if m else None
