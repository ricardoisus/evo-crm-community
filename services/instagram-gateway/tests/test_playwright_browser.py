"""Camada Playwright contra o Instagram falso local (Chromium headless; em produção roda com tela sob Xvfb).

Provam o fluxo e a detecção com os seletores de `selectors.py` contra páginas que imitam o comportamento real
observado na fase 0 (a página faz as chamadas; o gateway só navega, clica e lê as respostas). As respostas usam o
formato real (tests/fixtures/real) com valores fictícios.
"""
from __future__ import annotations

import httpx
import pytest

from instagram_gateway import selectors as S
from instagram_gateway.app import create_app
from instagram_gateway.config import Settings
from instagram_gateway.playwright_browser import PlaywrightBrowser, parse_count, parse_json_body, pick_image
from instagram_gateway.port import SessionBlocked
from instagram_gateway.store import Store

from .conftest import AUTH, TOKEN
from .fake_site import FakeInstagram

pytestmark = pytest.mark.browser


@pytest.fixture
def site():
    s = FakeInstagram().start()
    yield s
    s.stop()


@pytest.fixture
def pw_settings(tmp_path, site):
    return Settings(token=TOKEN, data_dir=tmp_path, base_url=site.url, headless=True, pace="off")


@pytest.fixture
async def pw(pw_settings):
    b = PlaywrightBrowser(pw_settings)
    yield b
    await b.close()


async def _noop():
    return None


async def test_check_session_ok(pw, site):
    chk = await pw.check_session()
    assert chk.logged_in and chk.ds_user_id == "111" and chk.username == "incon.vendas"
    assert site.api_calls == []  # checagem leve: nenhuma chamada à API interna


async def test_check_session_ignora_429_de_api(pw, site):
    """O 429 da fase 0 veio de um fetch fabricado; a checagem não faz fetch, então nada a marcar."""
    site.mode = "api_429"
    chk = await pw.check_session()
    assert chk.logged_in and chk.username == "incon.vendas"


async def test_429_na_propria_navegacao_e_limite(pw, site):
    site.mode = "nav_429"
    with pytest.raises(SessionBlocked) as e:
        await pw.check_session()
    assert e.value.motivo == "limite_de_acao"


async def test_check_session_login_e_checkpoint(pw, site):
    site.mode = "login"
    with pytest.raises(SessionBlocked) as e:
        await pw.check_session()
    assert e.value.motivo == "login_necessario"
    site.mode = "checkpoint"
    with pytest.raises(SessionBlocked) as e:
        await pw.check_session()
    assert e.value.motivo == "checkpoint"


async def test_followers_paginados(pw, site):
    res = await pw.list_followers("111")
    assert res.complete is True and res.motivo is None
    followers = res.items
    assert len(followers) == 60 and len({f.username for f in followers}) == 60
    assert followers[0].username == "seguidor000" and followers[0].is_private is True
    assert len([c for c in site.api_calls if "followers" in c]) == 5  # 12 por rolagem, como o modal real


async def test_followers_no_teto_sinaliza_incompleto(pw_settings, site):
    from dataclasses import replace

    b = PlaywrightBrowser(replace(pw_settings, followers_max=30))
    try:
        res = await b.list_followers("111")
    finally:
        await b.close()
    assert res.complete is False and res.motivo == "teto_atingido" and 30 <= len(res.items) < 60


async def test_followers_paginacao_interrompida_sinaliza_incompleto(pw, site, monkeypatch):
    monkeypatch.setattr(S, "FOLLOWERS_RESPONSE_WAIT_S", 1.0)
    ctx = await pw._context()
    await ctx.route("**/api/v1/friendships/111/followers/?count=12&max_id=24*", lambda route: route.abort())
    res = await pw.list_followers("111")
    assert res.complete is False and res.motivo == "paginacao_interrompida" and len(res.items) == 24


@pytest.mark.parametrize("mode,motivo", [("api_checkpoint", "checkpoint"), ("api_feedback", "limite_de_acao"),
                                         ("api_429", "limite_de_acao")])
async def test_followers_bloqueio_pela_api(pw, site, mode, motivo):
    await pw.check_session()
    site.mode = mode
    with pytest.raises(SessionBlocked) as e:
        await pw.list_followers("111")
    assert e.value.motivo == motivo


async def test_profile_formato_business_discovery_com_data_urls(pw, site):
    p = await pw.read_profile("ana.semijoias")
    assert p["username"] == "ana.semijoias" and p["name"] == "Ana Semijoias"
    assert p["biography"] == "Semijoias banhadas a ouro" and p["website"] == "https://ana.example"
    assert p["followers_count"] == 1234 and p["follows_count"] == 321 and p["media_count"] == 87
    assert p["is_private"] is False and p["is_business"] is False and p["category"] is None
    assert p["profile_picture_url"].startswith("data:image/jpeg;base64,")
    media = p["media"]["data"]
    assert len(media) == 9  # no máximo 9 do grid
    assert media[0]["caption"].startswith("Legenda 0") and media[0]["timestamp"].endswith("+0000")
    assert [m["media_type"] for m in media[:3]] == ["IMAGE", "VIDEO", "CAROUSEL_ALBUM"]
    assert all(m["media_url"].startswith("data:image/") for m in media)
    assert "graphql:PolarisProfilePageContentQuery" in site.api_calls  # quem consultou foi a página


def test_auxiliares_de_formato():
    assert parse_count("15") == 15 and parse_count("1.234") == 1234 and parse_count("1,2", "mil") == 1200
    assert parse_json_body('{"data": {"a": 1}}\n{"extensions": {}}') == {"data": {"a": 1}}
    assert parse_json_body("") is None
    node = {"image_versions2": {"candidates": [{"width": 1080, "url": "g"}, {"width": 640, "url": "m"},
                                               {"width": 320, "url": "p"}]}}
    assert pick_image(node) == "m"
    assert pick_image({"image_versions2": None, "carousel_media": [node]}) == "m"
    assert pick_image({}) is None


async def test_profile_inexistente(pw, site):
    from instagram_gateway.port import ProfileNotFound

    with pytest.raises(ProfileNotFound):
        await pw.read_profile("naoexiste")


async def test_envio_com_quebras_de_linha_shift_enter(pw, site):
    marks = []

    async def before_send():
        marks.append(len(site.sent))  # nada saiu antes do gesto de envio

    text = "Oi, Ana!\nVi seu perfil e adorei.\nPosso te mandar uma ideia?"
    r = await pw.send_message("ana.semijoias", text, before_send)
    assert r.status == "enviado" and r.thread_id == "340282366841710300949128"
    assert marks == [0]
    assert site.sent == [text]  # um único envio, com as quebras preservadas (Enter não enviou no meio)


async def test_envio_escolhe_username_exato(pw, site):
    r = await pw.send_message("ana", "oi", _noop)
    assert r.status == "enviado" and r.thread_id == "999"


async def test_usuario_nao_encontrado_nao_chama_before_send(pw, site):
    called = []

    async def before_send():
        called.append(1)

    r = await pw.send_message("ninguem.aqui", "oi", before_send)
    assert r.status == "nao_enviado" and r.motivo == "usuario_nao_encontrado" and not called and not site.sent


async def test_limite_de_acao_no_inbox(pw, site):
    site.mode = "limit_dialog"
    with pytest.raises(SessionBlocked) as e:
        await pw.send_message("ana.semijoias", "oi", _noop)
    assert e.value.motivo == "limite_de_acao" and not site.sent


async def test_falha_exibida_e_sem_confirmacao_viram_incerto(pw, site, monkeypatch):
    monkeypatch.setattr(S, "SEND_CONFIRM_TIMEOUT_S", 2.0)
    site.send_mode = "fail"
    r = await pw.send_message("ana.semijoias", "oi", _noop)
    assert r.status == "incerto" and r.motivo == "falha_exibida"
    site.send_mode = "silent"
    r = await pw.send_message("ana.semijoias", "oi de novo", _noop)
    assert r.status == "incerto" and r.motivo == "envio_nao_confirmado"


async def test_mensagem_igual_ja_no_historico_nao_confirma_envio(pw, site, monkeypatch):
    """Uma abertura anterior com o mesmo texto já está na conversa: só uma NOVA bolha confirma."""
    monkeypatch.setattr(S, "SEND_CONFIRM_TIMEOUT_S", 2.0)
    site.history = ["Oi, Ana!\nPosso te mandar uma ideia?"]
    site.send_mode = "silent"
    r = await pw.send_message("ana.semijoias", "Oi, Ana!\nPosso te mandar uma ideia?", _noop)
    assert r.status == "incerto" and r.motivo == "envio_nao_confirmado"


async def test_mensagem_recebida_com_mesmo_texto_nao_confirma_envio(pw, site, monkeypatch):
    """Exige mensagem de SAÍDA: o texto tem de sair do campo; uma mensagem recebida igual não confirma."""
    monkeypatch.setattr(S, "SEND_CONFIRM_TIMEOUT_S", 2.0)
    site.send_mode = "incoming"
    r = await pw.send_message("ana.semijoias", "Posso te mandar uma ideia?", _noop)
    assert r.status == "incerto" and r.motivo == "envio_nao_confirmado"


async def test_ponta_a_ponta_http_com_navegador_real(pw_settings, site, pw):
    """API completa + Playwright + site falso: status, seguidores, perfil, envio e repetição."""
    store = Store(pw_settings.db_path)
    app = create_app(pw_settings, pw, store)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw", headers=AUTH,
                                 timeout=60) as c:
        st = (await c.get("/status")).json()
        assert st["session"] == "ok" and st["ds_user_id"] == "111"
        f = (await c.get("/followers")).json()
        assert f["count"] == 60 and f["complete"] is True
        p = await c.get("/profiles/ana.semijoias")
        assert p.status_code == 200 and p.json()["profile_picture_url"].startswith("data:")
        body = {"username": "oricardohenrique_", "text": "Teste 1\nTeste 2", "idempotency_key": "fase0-1"}
        r1 = (await c.post("/messages", json=body)).json()
        r2 = (await c.post("/messages", json=body)).json()
        assert r1 == r2 == {"status": "enviado", "thread_id": "777"}
        assert site.sent == ["Teste 1\nTeste 2"]
        site.mode = "checkpoint"
        r = await c.post("/messages", json={**body, "idempotency_key": "fase0-2"})
        assert r.status_code == 423 and r.json()["motivo"] == "checkpoint"
    store.close()


# ---- Direct: leitura (nada é digitado) -----------------------------------------------------------------------------
async def test_lista_conversas_rolando_a_caixa_de_entrada_e_solicitacoes(pw, site):
    res = await pw.list_threads(1000)
    assert res.complete is True and res.motivo is None
    names = [t.username for t in res.items]
    assert names[:12] == [f"pessoa{i:02d}" for i in range(12)]  # 3 páginas de 5, na ordem da caixa
    pend = [t for t in res.items if t.folder == "PENDING"]
    assert [t.username for t in pend] == ["pedido.novo"]
    assert all(t.thread_key for t in res.items)
    assert site.sent == []
    assert not [c for c in site.api_calls if not c.startswith("graphql:")]  # nenhuma chamada fabricada


async def test_lista_conversas_com_teto(pw, site):
    res = await pw.list_threads(7)
    assert len(res.items) == 7 and res.complete is False and res.motivo == "teto_atingido"


async def test_historico_pelo_thread_key_com_mensagens_antigas(pw, site):
    t = site.threads[3]
    t["messages"] = [("saida" if i % 2 else "entrada", "texto", f"msg {i}") for i in range(45)]
    t["messages"][10] = ("entrada", "audio", "")
    t["messages"][11] = ("entrada", "whatsapp", "47 99999-0000")
    h = await pw.read_thread("pessoa03", t["thread_key"], 50)
    assert h.complete is True and h.opened is True and h.thread_key == t["thread_key"]
    assert len(h.messages) == 45
    assert [m.text for m in h.messages][:3] == ["msg 0", "msg 1", "msg 2"]  # do mais antigo ao mais novo
    assert h.messages[0].direction == "entrada" and h.messages[1].direction == "saida"
    assert h.messages[10].kind == "audio" and h.messages[10].text.startswith("[áudio")
    assert "47 99999-0000" in h.messages[11].text
    assert site.sent == [] and "graphql:IGDMessageListOffMsysQuery" in site.api_calls


async def test_historico_limitado_as_ultimas(pw, site):
    t = site.threads[1]
    t["messages"] = [("entrada", "texto", f"m{i}") for i in range(30)]
    h = await pw.read_thread("pessoa01", t["thread_key"], 10)
    assert [m.text for m in h.messages] == [f"m{i}" for i in range(20, 30)] and h.complete is False


async def test_historico_sem_thread_key_procura_na_caixa_e_nas_solicitacoes(pw, site):
    h = await pw.read_thread("pessoa08", None, 50)
    assert h.thread_key == site.threads[8]["thread_key"] and [m.text for m in h.messages] == ["Oi pessoa 8", "Resposta 8"]
    h2 = await pw.read_thread("pedido.novo", None, 50)
    assert h2.thread_key == "777001" and h2.messages[0].direction == "entrada"


async def test_historico_sem_conversa(pw, site):
    from instagram_gateway.port import ThreadNotFound
    with pytest.raises(ThreadNotFound):
        await pw.read_thread("ninguem", None, 50)
    with pytest.raises(ThreadNotFound):
        await pw.read_thread("pessoa02", site.threads[5]["thread_key"], 50)  # thread_key de outra pessoa


async def test_rota_threads_pelo_navegador(pw_settings, site):
    store = Store(pw_settings.db_path)
    b = PlaywrightBrowser(pw_settings)
    app = create_app(pw_settings, b, store)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw", headers=AUTH) as c:
            assert (await c.get("/status")).json()["session"] == "ok"
            r = await c.get("/threads")
            assert r.status_code == 200 and r.json()["count"] == 13 and r.json()["complete"] is True
            r = await c.get(f"/threads/pessoa04?thread_key={site.threads[4]['thread_key']}&limit=5")
            body = r.json()
            assert r.status_code == 200 and body["count"] == 2 and body["messages"][1]["direction"] == "entrada"
            assert set(body["messages"][0]) == {"id", "direction", "kind", "text", "sent_at"}
            assert (await c.get("/threads/ninguem")).status_code == 404
    finally:
        await b.close()
        store.close()
