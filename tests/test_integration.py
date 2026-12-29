"""Nginx local num porto efémero, com publicações e registos temporários."""
from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import unittest

from test_routes import env, example, images, project, render, routes
import diagnostics


class Application(BaseHTTPRequestHandler):
    def handle_request(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(404 if self.path == "/missing" else 200)
        if self.path == "/redirect":
            self.send_header("X-Accel-Redirect", "/about/")
        self.send_header("Set-Cookie", "session=abc; Path=/; HttpOnly")
        self.end_headers()
        if self.command != "HEAD" and self.path != "/empty":
            self.wfile.write(json.dumps(dict(path=self.path, method=self.command,
                                             headers=dict(self.headers), body=body.decode())).encode())

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = handle_request

    def log_message(self, *args):
        pass


@contextmanager
def application(port=0):
    with ThreadingHTTPServer(("127.0.0.1", port), Application) as server:
        thread = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


@unittest.skipUnless(shutil.which("nginx") and Path(os.getenv("NGINX_MIME", "/etc/nginx/mime.types")).is_file(),
                     "Requer nginx e mime.types")
class HTTP(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        doc = example()
        doc["routes"].append(dict(doc["routes"][0], id="empty", path="/empty/"))
        doc["routes"].append(dict(doc["routes"][0], id="off", enabled=False, path="/off/"))
        p = project.Project(dict(env(), SPA_MODE="true"), doc)
        for site in p.enabled_sites:
            root = self.base / ("routes/" + site.sid if site.suffix else "site")
            (root / "r-test/assets").mkdir(parents=True)
            (root / "current").symlink_to("r-test")
            if site.key != "empty":
                (root / "current/index.html").write_text(site.key)
                (root / "current/assets/app.js").write_text(site.key + "-js")
                (root / "current/assets/index.html").write_text(site.key + "-index")
                (root / "current/evil").symlink_to(self.base / "site/current/index.html")
        self.conf = self.base / "nginx.conf"
        self.configure(p)

    def configure(self, p, *, reload=False):
        # Só neste ensaio, trocar o IPv4 privado pelo servidor temporário de loopback.
        self.conf.write_text(render.nginx_text(p).replace("listen 8080", f"listen 127.0.0.1:{self.port}")
                             .replace("http://192.168.1.20:", "http://127.0.0.1:")
                             .replace("/tmp/", str(self.base)+"/").replace("/srv/", str(self.base)+"/")
                             .replace("/etc/nginx/mime.types", os.getenv("NGINX_MIME", "/etc/nginx/mime.types"))
                             .replace("/dev/stderr", "stderr").replace("/dev/stdout", str(self.base/"access.log")))
        if not reload:
            self.launch()
            return
        self.proc.send_signal(signal.SIGHUP)
        for _ in range(60):
            if images.proxies_ready(p):
                return
            time.sleep(.05)
        self.fail("O Nginx não ativou as alterações de proxy.")

    def launch(self):
        args = ["nginx", "-p", self.base, "-c", self.conf, "-e", "stderr"]
        subprocess.run(args + ["-t", "-q"], check=True)
        self.proc = subprocess.Popen(args + ["-g", "daemon off;"])
        self.addCleanup(self.stop)
        for _ in range(60):
            try:
                self.get("/")
                return
            except OSError:
                time.sleep(0.05)
        self.fail("O Nginx não arrancou.")

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=5)

    def get(self, url, method="GET", body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            conn.request(method, url, body=body, headers=headers or {})
            res = conn.getresponse()
            self.cookie = res.getheader("Set-Cookie")
            self.assertEqual(res.getheader("X-Content-Type-Options"), "nosniff")
            return res.status, res.read().decode(), res.getheader("Location")
        finally:
            conn.close()

    def test_proxy(self):
        self.assertEqual(self.get("/loja/")[0], 404)
        with application() as port:
            doc = routes.change(example(), "enable", "loja")
            service = doc["routes"][-1]
            service["upstream"] = f"http://192.168.1.20:{port}"
            doc["routes"].extend([
                dict(service, id="api", path="/loja/api/", strip_prefix=False),
                dict(service, id="closed", path="/loja/closed/", enabled=False),
                dict(doc["routes"][0], id="info", path="/loja/info/"),
            ])
            p = project.Project(dict(env(), SPA_MODE="true", HTTP_PORT=str(self.port)), doc)
            self.configure(p, reload=True)
            self.assertTrue(images.proxies_ready(p))
            self.assertEqual(self.get("/loja?x=1", "POST")[::2], (308, "/loja/?x=1"))
            self.assertEqual(self.get("/loja/", "HEAD")[:2], (200, ""))
            for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
                status, text, _ = self.get("/loja/orders?x=1&y=2", method, "a=1",
                                           {"Host": "example.test:8090", "Forwarded": "for=fake",
                                            "X-Forwarded-For": "fake", "X-Forwarded-Proto": "https",
                                            "X-Forwarded-Prefix": "/fake", "X-Forwarded-Port": "123"})
                self.assertEqual(status, 200)
                reply = json.loads(text)
                self.assertEqual((reply["method"], reply["path"], reply["body"]),
                                 (method, "/orders?x=1&y=2", "a=1"))
                headers = reply["headers"]
                self.assertEqual(headers["X-Forwarded-Prefix"], "/loja")
                self.assertEqual(headers["X-Forwarded-For"], "127.0.0.1")
                self.assertEqual(headers["X-Forwarded-Proto"], "http")
                self.assertEqual(headers["Host"], "example.test:8090")
                self.assertNotIn("Forwarded", headers)
                self.assertNotIn("X-Forwarded-Port", headers)
                self.assertIn("Path=/loja/", self.cookie)
            reply = json.loads(self.get("/loja/api/products?q=x", headers={"X-Forwarded-Prefix": "/x"})[1])
            self.assertEqual(reply["path"], "/loja/api/products?q=x")
            self.assertNotIn("X-Forwarded-Prefix", reply["headers"])
            self.assertEqual(json.loads(self.get("/loja/redirect")[1])["path"], "/redirect")
            self.assertEqual(self.get("/loja-extra/")[1], "main")
            for path in ("/", "/about", "/about/", "/loja/info/"):
                self.assertEqual(self.get(path, "POST")[0], 405)
            for path in ("/loja/missing", "/loja/.env", "/loja/key.pem", "/loja/closed", "/loja/closed/"):
                self.assertEqual(self.get(path)[0], 404)
            self.assertEqual(self.get("/loja/", "TRACE")[0], 405)
            self.assertEqual(self.get("/loja/%2e%2e/about/")[0], 400)
            self.assertEqual(images.http_status(p, "/loja/empty", check_body=False), 200)
        self.assertEqual(self.get("/loja/")[0], 502)
        self.assertTrue(images.proxies_ready(p))
        self.assertEqual(diagnostics.inspect_route(p, p.proxies["loja"], {"web"})["state"], "indisponível")
        self.assertEqual(self.get("/about/")[:2], (200, "about"))
        with application(port):
            self.assertEqual(diagnostics.inspect_route(p, p.proxies["loja"], {"web"})["state"], "ativa")
            self.assertEqual(json.loads(self.get("/loja/")[1])["path"], "/")
            off = project.Project(p.env, routes.change(doc, "disable", "loja"))
            self.configure(off, reload=True)
            self.assertEqual(self.get("/loja/orders", "POST")[0], 404)
            self.assertEqual(self.get("/loja/api/")[0], 200)
            self.assertEqual(self.get("/about/")[:2], (200, "about"))
            self.configure(p, reload=True)
            self.assertEqual(self.get("/loja/")[0], 200)

    def test_routes(self):
        for url, body in {"/": "main", "/docs/": "docs", "/about/": "about", "/about-us/": "main",
                          "/about/assets/app.js": "about-js", "/about/assets/": "about-index",
                          "/docs/manual/pt": "docs", "/projetos/": "projetos",
                          "/projetos/robotica/": "robotica", "/projetos/robotica/assets/app.js": "robotica-js"}.items():
            with self.subTest(url=url):
                self.assertEqual(self.get(url)[:2], (200, body))
        self.assertEqual(self.get("/about?a=1&b=2")[::2], (308, "/about/?a=1&b=2"))
        self.assertEqual(self.get("/docs/", "HEAD")[:2], (200, ""))
        self.assertEqual(self.get("/docs/", "POST")[0], 405)
        for url in ("/about/missing", "/docs/.env", "/docs/key.pem", "/off/", "/off/path", "/about/evil"):
            self.assertEqual(self.get(url)[0], 404, url)
        for url in ("/docs/../", "/docs/%2e%2e/private", "/about/%2Fdocs"):
            self.assertEqual(self.get(url)[0], 400, url)
        for url in ("/empty/", "/empty/test"):
            self.assertEqual(self.get(url)[0], 503)
        self.stop()
        self.launch()
        self.assertEqual(self.get("/docs/")[1], "docs")
