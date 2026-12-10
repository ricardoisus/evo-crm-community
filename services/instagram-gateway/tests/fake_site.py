"""Instagram falso local (HTML em tests/fixtures/site + API JSON mínima) para testar a camada Playwright.

Imita só o que `selectors.py` espera; não é uma cópia do Instagram.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

SITE = Path(__file__).parent / "fixtures" / "site"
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
        self.mode = "ok"  # ok | login | checkpoint | limit_dialog | api_checkpoint | api_feedback
        self.send_mode = "ok"  # ok | fail | silent
        self.account = "incon.vendas"
        self.followers = [{"username": f"seguidor{i:03d}", "full_name": f"Seguidor {i}", "is_private": i % 3 == 0,
                           "profile_pic_url": f"/img/s{i}.jpg"} for i in range(followers)]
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
                if path == "/":
                    return self._page("home.html")
                if path == "/direct/inbox/":
                    block = ('<div role="dialog"><p>Tente novamente mais tarde</p></div>'
                             if site.mode == "limit_dialog" else "")
                    return self._page("inbox.html", {"<!--BLOCK_DIALOG-->": block})
                if path.startswith("/direct/t/"):
                    return self._page("thread.html")
                return self._page("profile.html")

            def do_POST(self):  # noqa: N802
                if self.path == "/__sent":
                    n = int(self.headers.get("Content-Length") or 0)
                    text = self.rfile.read(n).decode("utf-8")
                    if site.send_mode != "fail":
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
                if path == "/api/v1/users/111/info/":
                    return self._json(200, {"user": {"pk": "111", "username": site.account}})
                if path == "/api/v1/friendships/111/followers/":
                    count = int((qs.get("count") or ["25"])[0])
                    start = int((qs.get("max_id") or ["0"])[0])
                    page = site.followers[start:start + count]
                    nxt = start + count
                    data = {"users": page, "status": "ok"}
                    if nxt < len(site.followers):
                        data["next_max_id"] = str(nxt)
                    return self._json(200, data)
                if path == "/api/v1/users/web_profile_info/":
                    name = (qs.get("username") or [""])[0]
                    if name == "naoexiste":
                        return self._json(404, {"status": "fail"})
                    edges = [{"node": {"__typename": "GraphVideo" if i == 1 else "GraphImage", "is_video": i == 1,
                                       "display_url": f"{site.url}/img/g{i}.jpg", "taken_at_timestamp": 1765400000 - i * 86400,
                                       "edge_media_to_caption": {"edges": [{"node": {"text": f"Legenda {i}\nlinha 2"}}]}}}
                             for i in range(12)]
                    return self._json(200, {"data": {"user": {
                        "username": name, "full_name": "Ana Semijoias", "biography": "Semijoias banhadas a ouro",
                        "external_url": "https://ana.example", "edge_followed_by": {"count": 1234},
                        "edge_follow": {"count": 321}, "is_private": False, "is_business_account": False,
                        "category_name": None, "profile_pic_url_hd": f"{site.url}/img/perfil.jpg",
                        "edge_owner_to_timeline_media": {"count": 87, "edges": edges}}}, "status": "ok"})
                return self._json(404, {"status": "fail"})

        return H
