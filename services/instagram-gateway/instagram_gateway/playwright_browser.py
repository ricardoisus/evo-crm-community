"""Implementação real da porta: Chromium com perfil persistente (headful sob Xvfb em produção).

Seletores e formatos vêm de `selectors.py` (conferidos na fase 0). Nenhuma chamada à API interna é fabricada:
o gateway navega e clica como uma pessoa e lê as respostas de rede que a própria página dispara. Nunca registra
texto de mensagem, cookies ou cabeçalhos. Ricardo usa a mesma janela pela tela remota (noVNC); o gateway trabalha numa aba própria.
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
from .direct import DirectMessage, DirectThread, parse_thread_page, parse_threads
from .pace import Pacer, typing_plan
from .port import (
    MOTIVO_LOGIN,
    BrowserUnavailable,
    INCOMPLETO_PAGINACAO,
    INCOMPLETO_TETO,
    Follower,
    FollowersResult,
    ProfileNotFound,
    SendResult,
    SessionBlocked,
    SessionCheck,
    ThreadHistory,
    ThreadNotFound,
    ThreadsResult,
)

log = logging.getLogger("instagram_gateway.browser")

MAX_GRID = 9
MAX_IMAGE_BYTES = 1_500_000
GRID_IMAGE_MIN_WIDTH = 480  # menor versão com pelo menos esta largura (data URL leve, ainda legível pela IA)

# Estado da conversa para confirmar o envio, comparado antes/depois do Enter: quantos nós de texto FORA do campo de
# digitação contêm o trecho (histórico + novas bolhas) e se o campo ainda contém o texto. Uma nova mensagem de SAÍDA
# é: o texto saiu do campo E apareceu um nó a mais com o trecho do que havia antes do Enter. Uma abertura anterior
# igual já está na contagem de antes; uma mensagem recebida igual não esvazia o nosso campo.
_SEND_STATE_JS = """
([snippet, composerSel]) => {
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n = 0, node;
  while ((node = w.nextNode())) {
    if ((node.nodeValue || '').includes(snippet) && !(node.parentElement && node.parentElement.closest('[contenteditable="true"]'))) n++;
  }
  let inComposer = false;
  for (const c of document.querySelectorAll(composerSel)) {
    if ((c.innerText || '').includes(snippet)) { inComposer = true; break; }
  }
  return {count: n, inComposer};
}
"""

# Rola a lista do diálogo (o primeiro elemento rolável dentro dele) até o fim.
_SCROLL_DIALOG_JS = """
(dialogSel) => {
  const d = document.querySelector(dialogSel);
  if (!d) return false;
  const els = [d, ...d.querySelectorAll('div')].filter(
    e => e.scrollHeight > e.clientHeight + 20 && /auto|scroll/.test(getComputedStyle(e).overflowY));
  if (!els.length) return false;
  els[0].scrollTop = els[0].scrollHeight;
  return true;
}
"""

# Nome da conta logada pelo primeiro link de perfil com foto (barra lateral).
_OWN_USERNAME_JS = """
(altRe) => {
  const re = new RegExp(altRe);
  for (const a of document.querySelectorAll('a[href]')) {
    const img = a.querySelector('img[alt]');
    if (!img) continue;
    const m = (img.getAttribute('alt') || '').match(re);
    if (m && m[1] && a.getAttribute('href') === '/' + m[1] + '/') return m[1];
  }
  return null;
}
"""


def parse_json_body(body: str) -> Any:
    """Corpo JSON da página; respostas GraphQL podem vir em várias linhas (streaming): usa a primeira com data."""
    body = (body or "").strip()
    if not body:
        return None
    try:
        return json.loads(body)
    except ValueError:
        pass
    first = None
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("data"):
            return obj
        first = first or obj
    return first


def parse_count(number: str, suffix: str | None = None) -> int | None:
    """'15' → 15; '1.234' → 1234; '1,2' + 'mil' → 1200; '3' + 'mi' → 3000000."""
    number = number.strip().rstrip(".,")
    mult = {"mil": 1_000, "k": 1_000, "mi": 1_000_000, "m": 1_000_000}.get((suffix or "").lower(), 1)
    try:
        if mult > 1:
            return int(float(number.replace(".", "").replace(",", ".")) * mult)
        return int(number.replace(".", "").replace(",", ""))
    except ValueError:
        return None


def check_payload(status: int, data: Any) -> None:
    """Sinais de bloqueio numa resposta que a PRÓPRIA página recebeu (nunca num fetch nosso)."""
    if isinstance(data, dict):
        for f in ("message", "error_type"):
            motivo = S.API_BLOCK_MESSAGES.get(str(data.get(f, "")).strip().lower())
            if motivo:
                raise SessionBlocked(motivo)
        if data.get("spam") is True:
            raise SessionBlocked("limite_de_acao")
    if status == 429:
        raise SessionBlocked("limite_de_acao")
    if status == 401:
        raise SessionBlocked(MOTIVO_LOGIN)


def gql_name(response) -> str:
    req = response.request
    name = req.headers.get("x-fb-friendly-name") or ""
    if not name:
        m = re.search(r"fb_api_req_friendly_name=([^&]+)", req.post_data or "")
        name = m.group(1) if m else ""
    return name


def pick_image(node: dict[str, Any]) -> str | None:
    """URL de imagem do post (vídeo → capa; carrossel → primeira), na menor versão >= GRID_IMAGE_MIN_WIDTH."""
    for src in (node, *((node.get("carousel_media") or [])[:1])):
        cands = ((src or {}).get("image_versions2") or {}).get("candidates") or []
        if cands:
            ok = [c for c in cands if (c.get("width") or 0) >= GRID_IMAGE_MIN_WIDTH]
            best = min(ok, key=lambda c: c.get("width") or 0) if ok else max(cands, key=lambda c: c.get("width") or 0)
            return best.get("url")
        if (src or {}).get("display_uri"):
            return src["display_uri"]
    return None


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
            resp = await page.goto(self.base + path, wait_until="domcontentloaded")
        except Exception as e:  # noqa: BLE001
            raise BrowserUnavailable("navegacao_falhou") from e
        if resp is not None and resp.status in S.NAV_LIMIT_STATUS:
            raise SessionBlocked("limite_de_acao")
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
        """Checagem leve, só com o que a página mostra: cookies, sem formulário de login, sem diálogo de bloqueio
        (o _goto já olha URL de checkpoint/login e diálogos) e o nome da conta pelo link do perfil na barra lateral."""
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
            username = await page.evaluate(_OWN_USERNAME_JS, S.OWN_PROFILE_IMG_ALT_RE)
        except Exception:  # noqa: BLE001 - sem o nome, segue com o cookie
            pass
        return SessionCheck(logged_in=True, ds_user_id=ds_user_id, username=username)

    def _collect(self, page, accept: Callable[[Any], bool]) -> tuple[list, Callable[[], None]]:
        """Guarda as respostas de rede da página que passam no filtro. Devolve (lista, desligar)."""
        got: list = []

        def on_response(r):
            try:
                if accept(r):
                    got.append(r)
            except Exception:  # noqa: BLE001
                pass

        page.on("response", on_response)
        return got, lambda: page.remove_listener("response", on_response)

    async def _wait_for(self, got: list, n: int, timeout_s: float) -> bool:
        deadline = time.monotonic() + timeout_s
        while len(got) < n:
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(0.2)
        return True

    async def _read_json(self, response) -> Any:
        try:
            body = await response.text()
        except Exception:  # noqa: BLE001 - corpo indisponível (página navegou)
            body = ""
        data = parse_json_body(body)
        check_payload(response.status, data)
        return data

    async def list_followers(self, ds_user_id: str) -> FollowersResult:
        """Abre o próprio perfil, clica em "seguidores" e rola o modal; lê as respostas que a página recebe.

        `complete` só é True quando a última página veio (sem next_max_id / has_more false). Teto atingido ou lista
        que parou de carregar devolvem o que foi lido com complete=False e o motivo: a Evo não conclui a importação."""
        page = await self._work_page()
        pattern = re.compile(S.FOLLOWERS_RESPONSE_RE)

        def accept(r):
            m = pattern.search(r.url)
            return bool(m) and (not ds_user_id or m.group(1) == str(ds_user_id))

        got, stop = self._collect(page, accept)
        try:
            await self._goto(page, S.PROFILE_PATH.format(username=self.settings.account))
            link = page.locator(S.PROFILE_HEADER).get_by_text(re.compile(S.FOLLOWERS_LINK_TEXT_RE, re.I)).first
            try:
                await self._human_click(page, link)
            except Exception as e:  # noqa: BLE001
                await self._detect_page_block(page)
                raise BrowserUnavailable("link_seguidores_ausente") from e
            out: list[Follower] = []
            seen: set[str] = set()
            done = 0
            stalls = 0
            complete, motivo = False, None
            while True:
                if not await self._wait_for(got, done + 1, S.FOLLOWERS_RESPONSE_WAIT_S):
                    await self._detect_page_block(page)
                    if done == 0:
                        raise BrowserUnavailable("seguidores_indisponiveis")
                    stalls += 1
                    if stalls >= S.FOLLOWERS_STALL_SCROLLS:
                        log.warning("seguidores: lista parou de carregar após %d páginas", done)
                        motivo = INCOMPLETO_PAGINACAO
                        break
                    await page.evaluate(_SCROLL_DIALOG_JS, S.DIALOG)
                    continue
                stalls = 0
                data = await self._read_json(got[done])
                done += 1
                if not isinstance(data, dict):
                    raise BrowserUnavailable("seguidores_formato_inesperado")
                for u in data.get("users") or []:
                    name = str(u.get("username") or "").lower()
                    if name and name not in seen:
                        seen.add(name)
                        out.append(Follower(username=name, full_name=u.get("full_name") or "",
                                            is_private=bool(u.get("is_private")),
                                            profile_pic_url=u.get("profile_pic_url")))
                if not data.get("next_max_id") or data.get("has_more") is False:
                    complete = True
                    break
                if len(out) >= self.settings.followers_max:
                    log.warning("seguidores: teto de %d atingido com mais páginas disponíveis", self.settings.followers_max)
                    motivo = INCOMPLETO_TETO
                    break
                await self.pacer.between_pages()
                await self._detect_page_block(page)
                if not await page.evaluate(_SCROLL_DIALOG_JS, S.DIALOG):
                    raise BrowserUnavailable("modal_seguidores_ausente")
            try:
                await page.keyboard.press("Escape")
            except Exception:  # noqa: BLE001
                pass
            return FollowersResult(out, complete=complete, motivo=None if complete else motivo)
        finally:
            stop()

    async def read_profile(self, username: str) -> dict[str, Any]:
        """Abre o perfil e lê as consultas GraphQL que a própria página dispara (dados + grid)."""
        page = await self._work_page()

        def accept(r):
            return any(p in r.url for p in S.GRAPHQL_PATH_PARTS) and gql_name(r) in (S.GQL_PROFILE, S.GQL_POSTS)

        got, stop = self._collect(page, accept)
        try:
            await self._goto(page, S.PROFILE_PATH.format(username=username))
            user = await self._profile_user(page, got, username)
            posts: list[dict[str, Any]] = []
            deadline = time.monotonic() + S.POSTS_RESPONSE_TIMEOUT_S
            while not posts and time.monotonic() < deadline:
                for r in [r for r in got if gql_name(r) == S.GQL_POSTS]:
                    data = await self._read_json(r)
                    conn = ((data or {}).get("data") or {}).get(S.GQL_POSTS_ROOT) or {}
                    edges = conn.get("edges") or []
                    if edges and ((edges[0].get("node") or {}).get("user") or {}).get("username", "").lower() \
                            not in ("", username.lower()):
                        continue  # posts de outra pessoa
                    posts = [e.get("node") or {} for e in edges]
                    if posts:
                        break
                if not posts:
                    await asyncio.sleep(0.3)
            header = ""
            try:
                header = await page.locator(S.PROFILE_HEADER).first.inner_text(timeout=3_000)
            except Exception:  # noqa: BLE001
                pass
        finally:
            stop()

        m = re.search(S.POSTS_COUNT_RE, header, re.I)
        media = []
        for node in posts[:MAX_GRID]:
            ts = node.get("taken_at")
            media.append({
                "caption": ((node.get("caption") or {}).get("text") or ""),
                "media_type": S.MEDIA_TYPE_V1.get(node.get("media_type"), "IMAGE"),
                "timestamp": datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000") if ts else None,
                # Sempre imagem (vídeo → capa), como data URL: a CDN do Instagram expira e bloqueia o provedor.
                "media_url": await self._image_data_url(pick_image(node)),
            })
        links = user.get("bio_links") or []
        return {
            "username": user.get("username") or username,
            "name": user.get("full_name") or "",
            "biography": user.get("biography") or "",
            "website": user.get("external_url") or (links[0].get("url") if links else None),
            "followers_count": user.get("follower_count"),
            "follows_count": user.get("following_count"),
            "media_count": parse_count(m.group(1), m.group(2)) if m else None,
            "is_private": bool(user.get("is_private")),
            "is_business": bool(user.get("is_business") or user.get("is_professional_account")),
            "category": user.get("category") or None,
            "profile_picture_url": await self._image_data_url(
                (user.get("hd_profile_pic_url_info") or {}).get("url") or user.get("profile_pic_url")),
            "media": {"data": media},
        }

    async def _profile_user(self, page, got: list, username: str) -> dict[str, Any]:
        deadline = time.monotonic() + S.PROFILE_RESPONSE_TIMEOUT_S
        checked = 0
        while time.monotonic() < deadline:
            mine = [r for r in got if gql_name(r) == S.GQL_PROFILE]
            for r in mine[checked:]:
                data = await self._read_json(r)
                user = ((data or {}).get("data") or {}).get("user")
                if isinstance(user, dict) and str(user.get("username") or "").lower() == username.lower():
                    return user
            checked = len(mine)
            try:
                body = (await page.locator("body").inner_text(timeout=2_000)).lower()
            except Exception:  # noqa: BLE001
                body = ""
            if any(t in body for t in S.PROFILE_NOT_FOUND_TEXTS):
                raise ProfileNotFound()
            await asyncio.sleep(0.4)
        await self._detect_page_block(page)
        raise BrowserUnavailable("perfil_indisponivel")

    # ---- Direct: leitura (nada é digitado) ---------------------------------------------------------------------------
    def _gql_filter(self, names: tuple[str, ...]) -> Callable[[Any], bool]:
        return lambda r: any(p in r.url for p in S.GRAPHQL_PATH_PARTS) and gql_name(r) in names

    async def _read_inbox_pages(self, page, got: list, start: int, add: Callable[[list[DirectThread]], bool],
                                max_pages: int | None = None) -> tuple[int, bool, str | None]:
        """Lê as páginas da caixa de entrada que a própria página dispara, rolando a lista. `add` recebe as conversas
        de cada página e devolve True para parar (achou o que queria / teto). Retorna (próximo índice, completa, motivo)."""
        done, stalls, pages = start, 0, 0
        while True:
            if not await self._wait_for(got, done + 1, S.INBOX_RESPONSE_WAIT_S):
                await self._detect_page_block(page)
                if pages == 0:
                    raise BrowserUnavailable("caixa_de_entrada_indisponivel")
                stalls += 1
                if stalls >= S.THREADS_STALL_SCROLLS:
                    log.warning("direct: lista de conversas parou de carregar após %d páginas", pages)
                    return done, False, INCOMPLETO_PAGINACAO
                await page.evaluate(S.THREAD_LIST_SCROLL_JS)
                continue
            stalls = 0
            data = await self._read_json(got[done])
            done += 1
            if gql_name(got[done - 1]) not in S.GQL_INBOX:
                continue
            threads, has_next = parse_threads(data)
            pages += 1
            if add(threads):
                return done, has_next is False, None if has_next is False else INCOMPLETO_TETO
            if has_next is False:
                return done, True, None
            if max_pages is not None and pages >= max_pages:
                return done, False, INCOMPLETO_TETO
            await self.pacer.between_pages()
            await self._detect_page_block(page)
            if not await page.evaluate(S.THREAD_LIST_SCROLL_JS):
                raise BrowserUnavailable("lista_conversas_ausente")

    async def _read_requests(self, page, got: list) -> list[DirectThread] | None:
        """Solicitações de mensagem (pasta PENDING): uma página, sem aceitar nada. None = não carregou."""
        start = len(got)
        await self._goto(page, S.REQUESTS_PATH)
        deadline = time.monotonic() + S.INBOX_RESPONSE_WAIT_S
        while time.monotonic() < deadline:
            for r in got[start:]:
                if gql_name(r) in S.GQL_REQUESTS:
                    threads, _ = parse_threads(await self._read_json(r))
                    for t in threads:
                        t.folder = "PENDING"
                    return threads
            await asyncio.sleep(0.3)
        await self._detect_page_block(page)
        return None

    async def list_threads(self, max_threads: int) -> ThreadsResult:
        """Conversas existentes: abre a caixa de entrada, rola a lista (a página busca as próximas) e lê as
        solicitações. Não abre nenhuma conversa."""
        page = await self._work_page()
        got, stop = self._collect(page, self._gql_filter(S.GQL_INBOX + S.GQL_REQUESTS))
        found: dict[str, DirectThread] = {}

        def add(threads: list[DirectThread]) -> bool:
            for t in threads:
                found.setdefault(t.thread_id or t.thread_key or t.username, t)
            return len(found) >= max_threads

        try:
            await self._goto(page, S.INBOX_PATH)
            _, complete, motivo = await self._read_inbox_pages(page, got, 0, add)
            if len(found) < max_threads:
                await self.pacer.between_actions()
                requests = await self._read_requests(page, got)
                if requests is None:
                    complete, motivo = False, motivo or "solicitacoes_nao_lidas"
                else:
                    add(requests)
        finally:
            stop()
        items = list(found.values())[:max_threads]
        log.info("direct: %d conversas lidas (completo=%s)", len(items), complete)
        return ThreadsResult(items, complete=complete, motivo=None if complete else motivo)

    async def _find_thread_key(self, page, got: list, username: str) -> str | None:
        """Sem thread_key: procura a conversa na caixa de entrada (primeiras páginas) e nas solicitações."""
        hit: list[str] = []

        def add(threads: list[DirectThread]) -> bool:
            for t in threads:
                if not t.is_group and t.username == username and t.thread_key:
                    hit.append(t.thread_key)
            return bool(hit)

        await self._goto(page, S.INBOX_PATH)
        await self._read_inbox_pages(page, got, 0, add, max_pages=S.FIND_THREAD_MAX_PAGES)
        if hit:
            return hit[0]
        await self.pacer.between_actions()
        for t in await self._read_requests(page, got) or []:
            if not t.is_group and t.username == username and t.thread_key:
                return t.thread_key
        return None

    async def read_thread(self, username: str, thread_key: str | None, limit: int) -> ThreadHistory:
        """Abre a conversa (/direct/t/<thread_key>/) e lê as mensagens que a página carrega; rola para cima (roda do
        mouse) para a página buscar as mais antigas, até `limit` ou o início. Abrir marca a conversa como vista."""
        page = await self._work_page()
        got, stop = self._collect(page, self._gql_filter(S.GQL_THREAD + S.GQL_INBOX + S.GQL_REQUESTS))
        try:
            key = thread_key or await self._find_thread_key(page, got, username)
            if not key:
                raise ThreadNotFound()
            start = len(got)
            await self._goto(page, S.THREAD_PATH.format(thread_key=key))
            detail, idx = None, start
            deadline = time.monotonic() + S.PROFILE_RESPONSE_TIMEOUT_S
            while detail is None and time.monotonic() < deadline:
                for r in got[idx:]:
                    idx += 1
                    if gql_name(r) != S.GQL_THREAD[0]:
                        continue
                    p = parse_thread_page(await self._read_json(r))
                    if p and username in p.usernames and p.thread_key in (None, key):
                        detail = p
                        break
                if detail is None:
                    await asyncio.sleep(0.3)
            if detail is None:
                await self._detect_page_block(page)
                if thread_key:
                    raise ThreadNotFound()  # thread_key de outra pessoa ou conversa apagada
                raise BrowserUnavailable("conversa_indisponivel")
            msgs: dict[str, DirectMessage] = {m.id: m for m in detail.messages}
            has_older, stalls, seen = detail.has_older, 0, len(got)
            while has_older and len(msgs) < limit and stalls < S.THREAD_STALL_SCROLLS:
                await self.pacer.between_pages()
                await self._detect_page_block(page)
                pane = await page.evaluate(S.MESSAGE_PANE_JS)
                if not pane:
                    break
                await page.mouse.move(pane["x"], pane["y"], steps=self.pacer.rng.randint(5, 12))
                for _ in range(6):
                    await page.mouse.wheel(0, -900)
                    await asyncio.sleep(0.25)
                # todas as páginas antigas que chegaram (uma rolagem pode disparar mais de uma)
                got_older = False
                wait_until = time.monotonic() + S.THREAD_OLDER_WAIT_S
                while time.monotonic() < wait_until:
                    for r in got[seen:]:
                        seen += 1
                        if gql_name(r) != S.GQL_THREAD[1]:
                            continue
                        p = parse_thread_page(await self._read_json(r), detail.viewer)
                        if p and p.thread_internal_id == detail.thread_internal_id:
                            got_older = True
                            for m in p.messages:
                                msgs.setdefault(m.id, m)
                            has_older = p.has_older
                    if got_older:
                        await asyncio.sleep(0.5)  # outra página da mesma rolagem pode estar chegando
                        if not any(gql_name(r) == S.GQL_THREAD[1] for r in got[seen:]):
                            break
                    else:
                        await asyncio.sleep(0.3)
                stalls = 0 if got_older else stalls + 1
        finally:
            stop()
        ordered = sorted(msgs.values(), key=lambda m: (m.timestamp_ms, m.id))
        trimmed = len(ordered) > limit
        log.info("direct: conversa lida (%d mensagens, completa=%s)", min(len(ordered), limit), not has_older and not trimmed)
        return ThreadHistory(username=username, thread_key=key, messages=ordered[-limit:],
                             complete=not has_older and not trimmed, opened=True)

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

        snippet = self._snippet(text)
        before = await self._send_state(page, snippet)
        if not before["inComposer"]:
            raise BrowserUnavailable("texto_nao_digitado")  # antes do gesto de envio: nada saiu
        # Ponto sem volta: a partir daqui um reenvio é proibido (gravado antes do Enter).
        await before_send()
        await page.keyboard.press("Enter")
        return await self._confirm_sent(page, snippet, before["count"])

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

    @staticmethod
    def _snippet(text: str) -> str:
        """Trecho final da mensagem (última linha, até 60 caracteres): cabe num único nó de texto do balão."""
        lines = [ln.strip() for ln in text.replace("\r", "\n").split("\n") if ln.strip()]
        return lines[-1][:60] if lines else text[:60]

    @staticmethod
    async def _send_state(page, snippet: str) -> dict[str, Any]:
        return await page.evaluate(_SEND_STATE_JS, [snippet, ", ".join(S.COMPOSER)])

    async def _confirm_sent(self, page, snippet: str, before: int) -> SendResult:
        """Só confirma uma NOVA mensagem de saída (ver _SEND_STATE_JS); o resto vira incerto, nunca reenvio."""
        deadline = time.monotonic() + S.SEND_CONFIRM_TIMEOUT_S
        while time.monotonic() < deadline:
            await asyncio.sleep(0.5)
            await self._detect_page_block(page)  # bloqueio aqui vira "incerto" na camada HTTP
            body = (await page.locator("body").inner_text()).lower()
            if any(t in body for t in S.SEND_FAILURE_TEXTS):
                return SendResult(status="incerto", motivo="falha_exibida", thread_id=self._thread_id(page))
            now = await self._send_state(page, snippet)
            if now["count"] > before and not now["inComposer"]:
                return SendResult(status="enviado", thread_id=self._thread_id(page))
        return SendResult(status="incerto", motivo="envio_nao_confirmado", thread_id=self._thread_id(page))

    @staticmethod
    def _thread_id(page) -> str | None:
        m = re.search(S.THREAD_URL_RE, page.url)
        return m.group(1) if m else None
