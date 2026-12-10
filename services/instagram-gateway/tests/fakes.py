"""Navegador falso para os testes da camada HTTP."""
from __future__ import annotations

import asyncio
from typing import Any

from instagram_gateway.port import Follower, FollowersResult, ProfileNotFound, SendResult, SessionBlocked, SessionCheck


class FakeBrowser:
    def __init__(self):
        self.logged_in = True
        self.username = "incon.vendas"
        self.ds_user_id = "111"
        self.block: str | None = None  # motivo levantado na próxima ação
        self.checks = 0
        self.sent: list[tuple[str, str]] = []  # (username, text) efetivamente "enviados"
        self.send_outcome = "enviado"  # enviado | nao_enviado | incerto | crash_before | crash_after | block_after
        self.gate: asyncio.Event | None = None  # segura o envio (simula ação demorada / timeout da Evo)
        self.followers_complete = True
        self.followers_motivo: str | None = None
        self.followers = [Follower("ana.semijoias", "Ana", False, "https://cdn/x.jpg"),
                          Follower("bia", "Bia", True, None)]
        self.profiles: dict[str, dict[str, Any]] = {"ana.semijoias": {"username": "ana.semijoias", "is_private": False,
                                                                      "media": {"data": []}}}

    async def check_session(self) -> SessionCheck:
        self.checks += 1
        if self.block:
            raise SessionBlocked(self.block)
        if not self.logged_in:
            return SessionCheck(logged_in=False)
        return SessionCheck(logged_in=True, ds_user_id=self.ds_user_id, username=self.username)

    async def list_followers(self, ds_user_id: str):
        if self.block:
            raise SessionBlocked(self.block)
        return FollowersResult(list(self.followers), self.followers_complete, self.followers_motivo)

    async def read_profile(self, username: str):
        if self.block:
            raise SessionBlocked(self.block)
        if username not in self.profiles:
            raise ProfileNotFound()
        return dict(self.profiles[username])

    async def send_message(self, username, text, before_send):
        if self.block:
            raise SessionBlocked(self.block)
        if self.gate is not None:
            await self.gate.wait()
        if self.send_outcome == "nao_enviado":
            return SendResult(status="nao_enviado", motivo="usuario_nao_encontrado")
        if self.send_outcome == "crash_before":
            raise RuntimeError("travou antes")
        await before_send()
        self.sent.append((username, text))
        if self.send_outcome == "crash_after":
            raise RuntimeError("travou depois")
        if self.send_outcome == "block_after":
            raise SessionBlocked("limite_de_acao")
        if self.send_outcome == "incerto":
            return SendResult(status="incerto", motivo="envio_nao_confirmado", thread_id="t1")
        return SendResult(status="enviado", thread_id="t1")

    async def close(self):
        pass
