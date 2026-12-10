"""Estado persistente do gateway (SQLite): sessão/bloqueio e idempotência das mensagens.

O texto da mensagem nunca é gravado; guardamos só um hash para detectar reuso indevido da chave.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .port import MOTIVO_NAO_CONFIRMADA, session_for

SCHEMA = """
CREATE TABLE IF NOT EXISTS session_state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  session TEXT NOT NULL,
  motivo TEXT,
  ds_user_id TEXT,
  checked_at TEXT,
  blocked_at TEXT,
  user_id_validated INTEGER NOT NULL DEFAULT 0  -- 1: ds_user_id gravado quando o nome da conta foi conferido
);
CREATE TABLE IF NOT EXISTS messages (
  idempotency_key TEXT PRIMARY KEY,
  username TEXT NOT NULL,
  text_sha256 TEXT NOT NULL,
  phase TEXT NOT NULL,          -- preparando | enviando | concluido
  response_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class SessionRow:
    session: str
    motivo: str | None
    ds_user_id: str | None
    checked_at: str | None
    blocked_at: str | None
    user_id_validated: bool = False


@dataclass
class MessageRow:
    idempotency_key: str
    username: str
    text_sha256: str
    phase: str
    response: dict[str, Any] | None


class Store:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)
            cols = {r[1] for r in self._db.execute("PRAGMA table_info(session_state)")}
            if "user_id_validated" not in cols:
                # Banco de versão anterior: o ds_user_id gravado nunca foi conferido contra o nome da conta.
                # Volta a exigir uma checagem que confirme a identidade antes de qualquer ação.
                self._db.execute("ALTER TABLE session_state ADD COLUMN user_id_validated INTEGER NOT NULL DEFAULT 0")
                self._db.execute(
                    "UPDATE session_state SET session = ?, motivo = ?, ds_user_id = NULL WHERE id = 1",
                    (session_for(MOTIVO_NAO_CONFIRMADA), MOTIVO_NAO_CONFIRMADA),
                )
            self._db.execute(
                "INSERT OR IGNORE INTO session_state (id, session, motivo) VALUES (1, ?, ?)",
                (session_for(MOTIVO_NAO_CONFIRMADA), MOTIVO_NAO_CONFIRMADA),
            )

    # ---- sessão -------------------------------------------------------------------------------------------------
    def session(self) -> SessionRow:
        with self._lock:
            row = self._db.execute(
                "SELECT session, motivo, ds_user_id, checked_at, blocked_at, user_id_validated FROM session_state "
                "WHERE id = 1"
            ).fetchone()
        return SessionRow(*row[:5], user_id_validated=bool(row[5]))

    def mark_ok(self, ds_user_id: str) -> None:
        """Só depois de conferir a identidade: nome == IG_GATEWAY_ACCOUNT, ou ds_user_id igual ao já validado."""
        if not ds_user_id:
            raise ValueError("mark_ok exige o ds_user_id conferido")
        with self._lock:
            self._db.execute(
                "UPDATE session_state SET session = 'ok', motivo = NULL, blocked_at = NULL, checked_at = ?, "
                "ds_user_id = ?, user_id_validated = 1 WHERE id = 1",
                (now_iso(), ds_user_id),
            )

    def mark_blocked(self, motivo: str) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE session_state SET session = ?, motivo = ?, checked_at = ?, "
                "blocked_at = COALESCE(blocked_at, ?) WHERE id = 1",
                (session_for(motivo), motivo, now_iso(), now_iso()),
            )

    # ---- idempotência -------------------------------------------------------------------------------------------
    def message(self, key: str) -> MessageRow | None:
        with self._lock:
            row = self._db.execute(
                "SELECT idempotency_key, username, text_sha256, phase, response_json FROM messages "
                "WHERE idempotency_key = ?",
                (key,),
            ).fetchone()
        if not row:
            return None
        return MessageRow(row[0], row[1], row[2], row[3], json.loads(row[4]) if row[4] else None)

    def begin_message(self, key: str, username: str, sha: str) -> None:
        ts = now_iso()
        with self._lock:
            self._db.execute(
                "INSERT INTO messages (idempotency_key, username, text_sha256, phase, created_at, updated_at) "
                "VALUES (?, ?, ?, 'preparando', ?, ?)",
                (key, username, sha, ts, ts),
            )

    def mark_sending(self, key: str) -> None:
        """Gravado (fsync) antes do gesto que envia: a partir daqui um reenvio é proibido."""
        with self._lock:
            self._db.execute(
                "UPDATE messages SET phase = 'enviando', updated_at = ? WHERE idempotency_key = ?", (now_iso(), key)
            )

    def finish_message(self, key: str, response: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE messages SET phase = 'concluido', response_json = ?, updated_at = ? WHERE idempotency_key = ?",
                (json.dumps(response, ensure_ascii=False), now_iso(), key),
            )

    def forget_message(self, key: str) -> None:
        """Só para tentativas que comprovadamente não enviaram nada (nao_enviado): a Evo pode tentar de novo."""
        with self._lock:
            self._db.execute("DELETE FROM messages WHERE idempotency_key = ? AND phase != 'enviando'", (key,))

    def close(self) -> None:
        with self._lock:
            self._db.close()
