"""Ritmo humano: atrasos aleatórios entre ações e digitação caractere a caractere.

Os limites de negócio (quantas aberturas por dia, intervalo entre aberturas) ficam na Evo. Aqui só se evita que
cada gesto dentro de uma ação pareça de robô.
"""
from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass, field
from typing import Awaitable, Callable

Sleep = Callable[[float], Awaitable[None]]


@dataclass
class Pacer:
    rng: random.Random = field(default_factory=random.Random)
    sleep: Sleep = asyncio.sleep
    enabled: bool = True
    # segundos
    action_pause: tuple[float, float] = (1.2, 3.5)
    page_pause: tuple[float, float] = (2.0, 5.0)  # entre páginas da lista de seguidores
    key_delay: tuple[float, float] = (0.06, 0.22)
    word_pause: tuple[float, float] = (0.15, 0.6)  # às vezes, depois de espaço/pontuação
    word_pause_chance: float = 0.15

    @classmethod
    def off(cls) -> "Pacer":
        return cls(enabled=False)

    async def _wait(self, bounds: tuple[float, float]) -> None:
        if self.enabled:
            await self.sleep(self.rng.uniform(*bounds))

    async def between_actions(self) -> None:
        await self._wait(self.action_pause)

    async def between_pages(self) -> None:
        await self._wait(self.page_pause)

    async def after_key(self, char: str) -> None:
        if not self.enabled:
            return
        await self.sleep(self.rng.uniform(*self.key_delay))
        if char in " ,.!?;:\n" and self.rng.random() < self.word_pause_chance:
            await self.sleep(self.rng.uniform(*self.word_pause))


def typing_plan(text: str) -> list[tuple[str, str]]:
    """Converte o texto em gestos de teclado: ('type', caractere) ou ('press', 'Shift+Enter').

    Quebras de linha viram Shift+Enter (Enter sozinho envia no Direct). \r\n e \r são normalizados.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    plan: list[tuple[str, str]] = []
    for ch in normalized:
        plan.append(("press", "Shift+Enter") if ch == "\n" else ("type", ch))
    return plan
