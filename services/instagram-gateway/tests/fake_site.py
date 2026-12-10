"""Instagram falso local (HTML em tests/fixtures/site + respostas no formato real de tests/fixtures/real).

Como no Instagram real (fase 0), as páginas é que chamam a API: o modal de seguidores busca
/api/v1/friendships/<id>/followers/ ao abrir e ao rolar; o perfil dispara GraphQL (PolarisProfilePageContentQuery e
PolarisProfilePostsQuery). O gateway só navega, clica e lê essas respostas. Valores são fictícios.
"""
from __future__ import annotations

import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

SITE = Path(__file__).parent / "fixtures" / "site"
REAL = Path(__file__).parent / "fixtures" / "real"


def _real(name: str) -> dict:
    return json.loads((REAL / name).read_text(encoding="utf-8"))
# JPEG mínimo (1x1) suficiente para virar data URL
JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a"
    "1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f000001050101010101"
    "0100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d01020300041105122131410613516107"
    "227114328191a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a"
    "636465666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7"
    "c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbd3ffd9"
)

USERS = [
    {"username": "ana.semijoias", "full_name": "Ana Semijoias", "thread": "340282366841710300949128"},
    {"username": "ana", "full_name": "Outra Ana", "thread": "999"},
    {"username": "oricardohenrique_", "full_name": "Ricardo", "thread": "777"},
]


class FakeInstagram:
    def __init__(self, followers: int = 60):
        # ok | login | checkpoint | limit_dialog | nav_429 | api_checkpoint | api_feedback | api_429
        # (api_* valem para as chamadas que a própria página faz)
        self.mode = "ok"
        self.send_mode = "ok"  # ok | fail | silent | incoming (campo não esvazia; chega mensagem recebida igual)
        self.history: list[str] = []  # mensagens já existentes na conversa
        self.account = "incon.vendas"
        self.followers = [{"username": f"seguidor{i:03d}", "full_name": f"Seguidor {i}", "is_private": i % 3 == 0,
                           "profile_pic_url": f"/img/s{i}.jpg"} for i in range(followers)]
        self.followers_page_size = 12  # como o modal real
        # Direct: conversas existentes (mais recente primeiro) e solicitações; mensagens da mais antiga para a mais nova,
        # cada uma (direção, tipo, texto) com tipo texto|audio|whatsapp.
        self.threads = [{"username": f"pessoa{i:02d}", "full_name": f"Pessoa {i}", "thread_key": str(500000 + i),
                         "id": str(900000 + i),
                         "messages": [("saida", "texto", f"Oi pessoa {i}"), ("entrada", "texto", f"Resposta {i}")]}
                        for i in range(12)]
        self.requests = [{"username": "pedido.novo", "full_name": "Pedido", "thread_key": "777001", "id": "977001",
                          "messages": [("entrada", "texto", "Quero saber mais")]}]
        self.inbox_page_size = 5
        self.thread_page_size = 20
        self.sent: list[str] = []
        self.api_calls: list[str] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._server.shutdown()
        self._server.server_close()

    # ------------------------------------------------------------------------------------------------------------
    def _handler(self):
        site = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *args):  # silencioso
                pass

            def _send(self, status, body: bytes, ctype="text/html; charset=utf-8", headers=None):
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                if site.mode != "login":
                    for c in ("ds_user_id=111", "sessionid=fake-session", "csrftoken=fake-csrf"):
                        self.send_header("Set-Cookie", f"{c}; Path=/")
                else:
                    for c in ("ds_user_id", "sessionid"):
                        self.send_header("Set-Cookie", f"{c}=; Path=/; Max-Age=0")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, status, data):
                self._send(status, json.dumps(data).encode(), "application/json")

            def _page(self, name, replace=None):
                html = (SITE / name).read_text(encoding="utf-8")
                for k, v in (replace or {}).items():
                    html = html.replace(k, v)
                self._send(200, html.encode())

            def _redirect(self, to):
                self._send(302, b"", headers={"Location": to})

            def do_GET(self):  # noqa: N802
                u = urlparse(self.path)
                path, qs = u.path, parse_qs(u.query)
                if path.startswith("/accounts/login"):
                    return self._page("login.html")
                if path.startswith("/challenge"):
                    return self._page("challenge.html")
                if path.startswith("/img/"):
                    return self._send(200, JPEG, "image/jpeg")
                if path.startswith("/api/"):
                    return self._api(path, qs)
                if path == "/__search":
                    q = (qs.get("q") or [""])[0].lower()
                    return self._json(200, [x for x in USERS if q and q in x["username"]])
                # páginas: aplicam o modo
                if site.mode == "login":
                    return self._redirect("/accounts/login/?next=" + path)
                if site.mode == "checkpoint":
                    return self._redirect("/challenge/abc/")
                if site.mode == "nav_429":
                    return self._send(429, b"")
                if path == "/":
                    return self._page("home.html")
                if path == "/direct/inbox/":
                    block = ('<div role="dialog"><p>Tente novamente mais tarde</p></div>'
                             if site.mode == "limit_dialog" else "")
                    return self._page("inbox.html", {"<!--BLOCK_DIALOG-->": block})
                if path == "/direct/requests/":
                    return self._page("requests.html")
                if path.startswith("/direct/t/") and site.thread(path.split("/")[3]):
                    return self._page("conversation.html")
                if path.startswith("/direct/t/"):
                    import html as _html
                    rows = "".join(f'<div class="msg">{_html.escape(t).replace(chr(10), "<br>")}</div>'
                                   for t in site.history)
                    return self._page("thread.html", {"<!--HISTORY-->": rows})
                name = path.strip("/").split("/")[0]
                if name == "naoexiste":
                    return self._page("notfound.html")
                own = name == site.account
                return self._page("profile.html", {"__OWN__": "true" if own else "false",
                                                   "__POSTS__": "15" if own else "87",
                                                   "__FOLLOWERS__": str(len(site.followers))})

            def do_POST(self):  # noqa: N802
                if self.path == "/api/graphql":
                    n = int(self.headers.get("Content-Length") or 0)
                    body = parse_qs(self.rfile.read(n).decode("utf-8"))
                    return self._graphql(self.headers.get("X-FB-Friendly-Name") or "",
                                         json.loads((body.get("variables") or ["{}"])[0]))
                if self.path == "/__sent":
                    n = int(self.headers.get("Content-Length") or 0)
                    text = self.rfile.read(n).decode("utf-8")
                    if site.send_mode not in ("fail", "incoming"):
                        site.sent.append(text)
                    return self._send(200, site.send_mode.encode(), "text/plain")
                self._send(404, b"")

            def _api(self, path, qs):
                site.api_calls.append(path)
                if self.headers.get("X-IG-App-ID") is None:
                    return self._json(400, {"message": "useragent mismatch", "status": "fail"})
                if site.mode == "login":
                    return self._json(401, {"message": "login_required", "status": "fail"})
                if site.mode == "api_checkpoint":
                    return self._json(400, {"message": "checkpoint_required", "status": "fail"})
                if site.mode == "api_feedback":
                    return self._json(400, {"message": "feedback_required", "spam": True, "status": "fail"})
                if site.mode == "api_429":
                    return self._send(429, b"", "application/json")
                if path == "/api/v1/friendships/111/followers/":
                    count = int((qs.get("count") or ["12"])[0])
                    start = int((qs.get("max_id") or ["0"])[0])
                    data = _real("followers_page.json")
                    tpl = data["users"][0]
                    data["users"] = [{**copy.deepcopy(tpl), **u, "pk": str(5000 + start + i)}
                                     for i, u in enumerate(site.followers[start:start + count])]
                    data["page_size"] = count
                    nxt = start + count
                    data["has_more"] = nxt < len(site.followers)
                    if data["has_more"]:
                        data["next_max_id"] = str(nxt)
                    else:
                        data.pop("next_max_id", None)
                    return self._json(200, data)
                return self._json(404, {"status": "fail"})

            def _graphql(self, name, variables):
                site.api_calls.append("graphql:" + name)
                if site.mode == "api_checkpoint":
                    return self._json(400, {"message": "checkpoint_required", "status": "fail"})
                username = variables.get("username") or ""
                if name == "PolarisProfilePageContentQuery":
                    data = _real("profile_page_content.json")
                    data["data"]["user"].update({"username": username, "full_name": "Ana Semijoias",
                                                 "biography": "Semijoias banhadas a ouro", "external_url": "https://ana.example",
                                                 "follower_count": 1234, "following_count": 321, "is_business": False,
                                                 "is_professional_account": False, "category": "",
                                                 "hd_profile_pic_url_info": {"url": f"{site.url}/img/perfil.jpg"}})
                    return self._json(200, data)
                if name == "PolarisProfilePostsQuery":
                    data = _real("profile_posts.json")
                    tpl = data["data"]["xdt_api__v1__feed__user_timeline_graphql_connection"]["edges"][0]
                    edges = []
                    for i in range(12):
                        e = copy.deepcopy(tpl)
                        node = e["node"]
                        node["media_type"] = 2 if i == 1 else (8 if i == 2 else 1)
                        node["taken_at"] = 1765400000 - i * 86400
                        node["caption"]["text"] = f"Legenda {i}\nlinha 2"
                        node["user"]["username"] = username
                        for c in node["image_versions2"]["candidates"]:
                            c["url"] = f"{site.url}/img/g{i}_{c['width']}.jpg"
                        if i == 2:  # carrossel: a imagem vem do primeiro item
                            node["carousel_media"] = [{"image_versions2": node.pop("image_versions2")}]
                        edges.append(e)
                    data["data"]["xdt_api__v1__feed__user_timeline_graphql_connection"]["edges"] = edges
                    # como no real, o corpo pode trazer mais de um objeto JSON (um por linha)
                    body = json.dumps(data) + "\n" + json.dumps({"extensions": {"is_final": True}})
                    return self._send(200, body.encode(), "application/json")
                if name in ("PolarisDirectInboxQuery", "IGDThreadListProfessionalOffMsysPaginationQuery"):
                    return self._json(200, site.inbox_response(name, int(variables.get("cursor") or 0)))
                if name == "PolarisDirectMessageRequestQuery":
                    return self._json(200, site.requests_response())
                if name in ("IGDThreadDetailQuery", "IGDMessageListOffMsysQuery"):
                    t = site.thread(str(variables.get("thread_key") or ""))
                    if not t:
                        return self._json(200, {"data": {"get_slide_thread_nullable": None}})
                    return self._json(200, site.thread_response(name, t, int(variables.get("cursor") or 0)))
                return self._json(200, {"data": {}, "extensions": {"is_final": True}})

        return H

    # ---- Direct (formato real de tests/fixtures/real/direct_*.json) -------------------------------------------------
    VIEWER = "10000000000000008"

    def thread(self, key: str):
        return next((t for t in self.threads + self.requests if t["thread_key"] == key), None)

    def _thread_node(self, t: dict, folder: str = "INBOX") -> dict:
        tpl = _real("direct_inbox.json")["data"]["get_slide_mailbox_for_iris_subscription"]["threads_by_folder"]
        node = copy.deepcopy(tpl["edges"][0]["node"])
        th = node["as_ig_direct_thread"]
        th.update({"id": t["id"], "thread_key": t["thread_key"], "is_group": False, "system_folder": folder,
                   "messaging_folder_tag": folder})
        th["users"] = [{**copy.deepcopy(th["users"][0]), "username": t["username"], "full_name": t["full_name"]}]
        th["viewer"]["interop_messaging_user_fbid"] = self.VIEWER
        node["id"] = t["id"]
        return {"node": node, "cursor": "c" + t["id"]}

    def inbox_response(self, name: str, start: int) -> dict:
        page = self.threads[start:start + self.inbox_page_size]
        nxt = start + self.inbox_page_size
        conn = {"edges": [self._thread_node(t) for t in page],
                "page_info": {"end_cursor": str(nxt), "has_next_page": nxt < len(self.threads)}}
        if name == "PolarisDirectInboxQuery":
            return {"data": {"get_slide_mailbox_for_iris_subscription": {
                "__typename": "SlideMailbox", "threads_by_folder": copy.deepcopy(conn),
                "threads_by_system_folder_and_ig_inbox_folder": conn, "id": self.VIEWER}}}
        return {"data": {"fetch__SlideMailbox": {"threads_by_system_folder_and_ig_inbox_folder": conn, "id": self.VIEWER}}}

    def requests_response(self) -> dict:
        conn = {"edges": [self._thread_node(t, "PENDING") for t in self.requests],
                "page_info": {"end_cursor": "x", "has_next_page": False}}
        return {"data": {"get_slide_mailbox_for_iris_subscription": {"threads_by_folder": conn, "id": self.VIEWER},
                         "spamMailbox": None}}

    def _message_node(self, t: dict, i: int, msg: tuple) -> dict:
        direction, kind, text = msg
        detail = _real("direct_thread_detail.json")["data"]["get_slide_thread_nullable"]["as_ig_direct_thread"]
        if kind == "audio":
            src = _real("direct_thread_detail_audio.json")["data"]["get_slide_thread_nullable"]["as_ig_direct_thread"]
            node = copy.deepcopy(next(e["node"] for e in src["slide_messages"]["edges"] if e["node"]["content_type"] == "AUDIOS"))
        elif kind == "whatsapp":
            src = _real("direct_thread_detail_xma.json")["data"]["get_slide_thread_nullable"]["as_ig_direct_thread"]
            node = copy.deepcopy(next(e["node"] for e in src["slide_messages"]["edges"]
                                      if e["node"]["content_type"] == "WHATS_APP_NUMBER_SHARE_XMA"))
            node["content"]["xma_text_body"] = text
        else:
            node = copy.deepcopy(next(e["node"] for e in detail["slide_messages"]["edges"] if e["node"]["content_type"] == "TEXT"))
            node["text_body"] = text
            node["content"]["text_body"] = text
        node["id"] = f"mid.$t{t['thread_key']}m{i}"
        node["tombstone_reason"] = None
        node["sender_fbid"] = self.VIEWER if direction == "saida" else "20000000000000001"
        node["timestamp_ms"] = str(1765000000000 + i * 60000)
        return {"node": node, "cursor": f"m{i}"}

    def thread_response(self, name: str, t: dict, skip: int) -> dict:
        """Da mais nova para a mais antiga, thread_page_size por vez; cursor = quantas já foram (como a página real)."""
        msgs = list(enumerate(t["messages"]))[::-1]
        chunk = msgs[skip:skip + self.thread_page_size]
        more = skip + self.thread_page_size < len(msgs)
        conn = {"edges": [self._message_node(t, i, m) for i, m in chunk],
                "page_info": {"end_cursor": str(skip + self.thread_page_size), "has_next_page": more,
                              "has_previous_page": skip > 0, "start_cursor": "s"}}
        if name == "IGDMessageListOffMsysQuery":
            return {"data": {"fetch__SlideThread": {"as_ig_direct_thread": {"slide_messages": conn, "id": t["id"]},
                                                     "id": t["id"]}}}
        detail = copy.deepcopy(_real("direct_thread_detail.json"))
        th = detail["data"]["get_slide_thread_nullable"]["as_ig_direct_thread"]
        th.update({"id": t["id"], "thread_key": t["thread_key"], "slide_messages": conn, "is_group": False})
        th["users"] = [{**th["users"][0], "username": t["username"], "full_name": t["full_name"]}]
        th["viewer"]["interop_messaging_user_fbid"] = self.VIEWER
        return detail
