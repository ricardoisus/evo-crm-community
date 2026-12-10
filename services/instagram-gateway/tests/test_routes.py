"""Rotas, autenticação, fila (409), bloqueio (423) e formatos do contrato."""
from __future__ import annotations

import asyncio
import logging

import httpx
import pytest

from instagram_gateway.config import ConfigError, Settings

from .conftest import AUTH, TOKEN


# ---- autenticação ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer errado"}, {"Authorization": TOKEN},
                                     {"Authorization": f"bearer {TOKEN}"}, {"Authorization": f"Bearer {TOKEN}x"}])
@pytest.mark.parametrize("method,path", [("GET", "/status"), ("GET", "/followers"), ("GET", "/profiles/ana"),
                                         ("POST", "/messages"), ("GET", "/nao-existe"), ("GET", "/docs"),
                                         ("GET", "/threads"), ("GET", "/threads/ana")])
async def test_sem_token_correto_recebe_401(app, browser, headers, method, path):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw") as c:
        r = await c.request(method, path, headers=headers)
    assert r.status_code == 401
    assert r.json() == {"erro": "nao_autorizado"}
    assert browser.checks == 0 and browser.sent == []


def test_token_obrigatorio_e_fora_do_repr():
    with pytest.raises(ConfigError):
        Settings.from_env({"IG_GATEWAY_TOKEN": "curto"})
    s = Settings.from_env({"IG_GATEWAY_TOKEN": TOKEN})
    assert TOKEN not in repr(s) and TOKEN not in str(s)
    assert s.account == "incon.vendas" and s.port == 8790 and s.headless is False


async def test_rota_inexistente_com_token_404(client):
    r = await client.get("/nao-existe")
    assert r.status_code == 404


# ---- status ---------------------------------------------------------------------------------------------------------
async def test_status_formato_e_cache_de_5_min(client, browser, clock):
    r = await client.get("/status")
    assert r.status_code == 200
    body = r.json()
    assert body["session"] == "ok" and body["account"] == "incon.vendas" and body["ds_user_id"] == "111"
    assert body["busy"] is False and "motivo" not in body and body["checked_at"]
    await client.get("/status")
    assert browser.checks == 1  # cache
    clock.now += 301
    await client.get("/status")
    assert browser.checks == 2


async def test_status_inicial_sem_login(client, browser):
    browser.logged_in = False
    body = (await client.get("/status")).json()
    assert body["session"] == "login_necessario" and body["motivo"] == "login_necessario"


async def test_conta_divergente_bloqueia(client, browser):
    browser.username = "outra.conta"
    body = (await client.get("/status")).json()
    assert body["session"] == "bloqueada" and body["motivo"] == "conta_divergente"


async def test_acao_antes_de_confirmar_sessao_recebe_423(client):
    r = await client.get("/followers")
    assert r.status_code == 423
    assert r.json() == {"erro": "sessao_bloqueada", "session": "login_necessario", "motivo": "sessao_nao_confirmada"}


# ---- seguidores e perfis --------------------------------------------------------------------------------------------
async def test_followers_formato(ready):
    r = await ready.get("/followers")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 2 and body["read_at"].endswith("Z")
    assert body["followers"][0] == {"username": "ana.semijoias", "full_name": "Ana", "is_private": False,
                                    "profile_pic_url": "https://cdn/x.jpg"}


async def test_profile_ok_404_e_username_invalido(ready):
    r = await ready.get("/profiles/@Ana.Semijoias")
    assert r.status_code == 200 and r.json()["username"] == "ana.semijoias" and "read_at" in r.json()
    r = await ready.get("/profiles/ninguem")
    assert r.status_code == 404 and r.json() == {"erro": "perfil_nao_encontrado"}
    r = await ready.get("/profiles/nome com espaco")
    assert r.status_code == 422 and r.json()["erro"] == "requisicao_invalida"


# ---- bloqueio (423) -------------------------------------------------------------------------------------------------
async def test_checkpoint_bloqueia_ate_sessao_confirmada(ready, browser, clock):
    browser.block = "checkpoint"
    r = await ready.get("/followers")
    assert r.status_code == 423
    assert r.json() == {"erro": "sessao_bloqueada", "session": "bloqueada", "motivo": "checkpoint"}
    # persiste: mesmo com o Instagram "normal" de novo, as ações seguem recusadas até a confirmação
    browser.block = None
    for path in ("/followers", "/profiles/ana.semijoias"):
        assert (await ready.get(path)).status_code == 423
    r = await ready.post("/messages", json={"username": "x", "text": "oi", "idempotency_key": "k"})
    assert r.status_code == 423 and browser.sent == []
    st = (await ready.get("/status")).json()  # cache ainda válido: não checa, continua bloqueada
    assert st["session"] == "bloqueada" and st["motivo"] == "checkpoint" and st["blocked_at"]
    clock.now += 301  # Ricardo resolveu pela tela remota; a checagem leve confirma
    assert (await ready.get("/status")).json()["session"] == "ok"
    assert (await ready.get("/followers")).status_code == 200


async def test_bloqueio_persiste_apos_reinicio(settings, browser, store, clock):
    from instagram_gateway.app import create_app
    from instagram_gateway.store import Store

    store.mark_blocked("checkpoint")
    store.close()
    app2 = create_app(settings, browser, Store(settings.db_path), clock=clock)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://gw", headers=AUTH) as c:
        assert (await c.get("/followers")).status_code == 423


async def test_limite_de_acao_so_volta_por_confirmacao(ready, browser, clock):
    browser.block = "limite_de_acao"
    assert (await ready.get("/followers")).status_code == 423
    browser.block = None
    clock.now += 301
    st = (await ready.get("/status")).json()
    assert st["session"] == "bloqueada" and st["motivo"] == "limite_de_acao"
    r = await ready.post("/session/confirm")
    assert r.status_code == 200 and r.json()["session"] == "ok"


async def test_confirmacao_com_instagram_ainda_bloqueado_mantem_423(ready, browser):
    browser.block = "checkpoint"
    assert (await ready.get("/followers")).status_code == 423
    r = await ready.post("/session/confirm")
    assert r.json()["session"] == "bloqueada"


async def test_login_pedido_no_meio_da_acao(ready, browser):
    browser.block = "login_necessario"
    r = await ready.get("/profiles/ana.semijoias")
    assert r.status_code == 423 and r.json()["session"] == "login_necessario"


# ---- fila de uma ação (409) -----------------------------------------------------------------------------------------
async def test_segunda_acao_simultanea_recebe_409(ready, browser):
    browser.gate = asyncio.Event()
    first = asyncio.create_task(ready.post("/messages", json={"username": "ana", "text": "oi", "idempotency_key": "p1"}))
    await asyncio.sleep(0.05)
    r = await ready.get("/followers")
    assert r.status_code == 409 and r.json() == {"erro": "ocupado"}
    r = await ready.post("/messages", json={"username": "bia", "text": "oi", "idempotency_key": "p2"})
    assert r.status_code == 409
    st = (await ready.get("/status")).json()
    assert st["busy"] is True  # status responde mesmo ocupado, sem tocar no navegador
    browser.gate.set()
    assert (await first).json()["status"] == "enviado"
    assert (await ready.get("/followers")).status_code == 200
    assert browser.sent == [("ana", "oi")]


# ---- validação e logs -----------------------------------------------------------------------------------------------
async def test_422_nao_ecoa_texto(ready):
    secreto = "texto-muito-secreto"
    r = await ready.post("/messages", json={"username": "a b", "text": secreto, "idempotency_key": "k"})
    assert r.status_code == 422 and secreto not in r.text
    assert r.json()["erro"] == "requisicao_invalida" and "username" in r.json()["campos"]
    r = await ready.post("/messages", json={"username": "ana", "text": "x" * 1001, "idempotency_key": "k"})
    assert r.status_code == 422 and "x" * 50 not in r.text


async def test_logs_sem_texto_nem_token_nem_username_de_perfil(ready, caplog):
    caplog.set_level(logging.DEBUG)
    await ready.post("/messages", json={"username": "ana", "text": "MENSAGEM-SIGILOSA", "idempotency_key": "p9"})
    await ready.get("/profiles/ana.semijoias")
    joined = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))  # httpx = cliente de teste
    assert "MENSAGEM-SIGILOSA" not in joined and TOKEN not in joined and "ana.semijoias" not in joined
    assert "/profiles/{username}" in joined


# ---- identidade da conta antes de liberar (revisão PR #50) ----------------------------------------------------------
async def test_sem_username_na_primeira_checagem_nao_libera(client, browser):
    browser.username = None  # a página não mostrou o nome da conta
    body = (await client.get("/status")).json()
    assert body["session"] != "ok" and body["motivo"] == "conta_nao_confirmada"
    r = await client.post("/session/confirm")  # "Já resolvi, retomar" também não libera sem identidade
    assert r.json()["session"] != "ok" and r.json()["motivo"] == "conta_nao_confirmada"
    assert (await client.get("/followers")).status_code == 423


async def test_sem_username_libera_so_com_ds_user_id_validado_antes(ready, browser, clock):
    browser.block = "checkpoint"
    assert (await ready.get("/followers")).status_code == 423
    browser.block = None
    browser.username = None
    clock.now += 301
    assert (await ready.get("/status")).json()["session"] == "ok"  # mesmo ds_user_id validado pelo nome antes
    browser.block = "checkpoint"
    assert (await ready.get("/followers")).status_code == 423
    browser.block = None
    browser.ds_user_id = "999"  # outra conta aberta e o nome não aparece
    r = await ready.post("/session/confirm")
    assert r.json()["session"] == "bloqueada" and r.json()["motivo"] == "conta_divergente"
    assert (await ready.get("/followers")).status_code == 423


async def test_conta_divergente_nao_libera_pelo_confirm(ready, browser):
    browser.username = "outra.conta"
    browser.ds_user_id = "999"
    r = await ready.post("/session/confirm")
    assert r.json()["session"] == "bloqueada" and r.json()["motivo"] == "conta_divergente"


async def test_sessao_ok_antiga_sem_identidade_validada_e_rechecada(settings, browser, clock):
    """Banco de versão anterior: session ok com ds_user_id nunca validado pelo nome → volta a exigir checagem."""
    import sqlite3

    from instagram_gateway.app import create_app
    from instagram_gateway.store import Store

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(settings.db_path)
    db.executescript("""
      CREATE TABLE session_state (id INTEGER PRIMARY KEY CHECK (id = 1), session TEXT NOT NULL, motivo TEXT,
        ds_user_id TEXT, checked_at TEXT, blocked_at TEXT);
      INSERT INTO session_state (id, session, ds_user_id) VALUES (1, 'ok', '999');
    """)
    db.commit()
    db.close()
    st = Store(settings.db_path)
    assert st.session().session != "ok"
    app2 = create_app(settings, browser, st, clock=clock)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://gw", headers=AUTH) as c:
        assert (await c.get("/followers")).status_code == 423
        body = (await c.get("/status")).json()
        assert body["session"] == "ok" and body["ds_user_id"] == "111"
    st.close()


# ---- leitura de seguidores incompleta (revisão PR #50) --------------------------------------------------------------
async def test_followers_completo_por_padrao(ready):
    body = (await ready.get("/followers")).json()
    assert body["complete"] is True and "motivo" not in body


async def test_followers_incompleto_sinalizado(ready, browser):
    browser.followers_complete = False
    browser.followers_motivo = "teto_atingido"
    body = (await ready.get("/followers")).json()
    assert body["complete"] is False and body["motivo"] == "teto_atingido" and body["count"] == 2


# ---- Direct: leitura -----------------------------------------------------------------------------------------------
async def test_threads_formato(ready, browser):
    r = await ready.get("/threads")
    body = r.json()
    assert r.status_code == 200 and body["count"] == 2 and body["complete"] is True and body["read_at"]
    t = body["threads"][0]
    assert t == {"username": "ana.semijoias", "full_name": "Ana", "thread_key": "111222", "thread_id": "9001",
                 "folder": "INBOX", "is_group": False, "last_activity_at": "2026-12-10T12:00:00.000Z",
                 "usernames": ["ana.semijoias"]}
    assert (await ready.get("/threads?max=1")).json()["count"] == 1
    assert (await ready.get("/threads?max=0")).status_code == 422
    browser.threads_complete = False
    body = (await ready.get("/threads")).json()
    assert body["complete"] is False and body["motivo"] == "paginacao_interrompida"


async def test_historico_formato_e_validacao(ready, browser):
    r = await ready.get("/threads/@Ana.Semijoias?thread_key=111222&limit=1")
    body = r.json()
    assert r.status_code == 200 and body["username"] == "ana.semijoias" and body["count"] == 1
    assert body["messages"] == [{"id": "m2", "direction": "entrada", "kind": "audio", "text": "[áudio de 12s]",
                                 "sent_at": "2026-12-09T12:05:00.000Z"}]
    assert body["complete"] is True and body["opened"] is True
    assert browser.thread_reads[-1] == ("ana.semijoias", "111222", 1)
    assert (await ready.get("/threads/ninguem")).json() == {"erro": "conversa_nao_encontrada"}
    assert (await ready.get("/threads/ninguem")).status_code == 404
    assert (await ready.get("/threads/ana?thread_key=abc")).status_code == 422
    assert (await ready.get("/threads/ana?limit=500")).status_code == 422
    assert (await ready.get("/threads/a b")).status_code == 422


async def test_leitura_do_direct_respeita_bloqueio_e_fila(ready, browser):
    browser.block = "checkpoint"
    r = await ready.get("/threads")
    assert r.status_code == 423 and r.json()["motivo"] == "checkpoint"
    assert (await ready.get("/threads/ana.semijoias")).status_code == 423
    browser.block = None
    gw = ready._transport.app.state.gateway
    await gw.lock.acquire()
    try:
        assert (await ready.get("/threads")).status_code == 409
    finally:
        gw.lock.release()
