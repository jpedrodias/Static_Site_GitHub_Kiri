"""Nginx local num porto efémero, com publicações e registos temporários."""
import http.client
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

from test_routes import env, example, project, render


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
        self.conf.write_text(render.nginx_text(p).replace("listen 8080", f"listen 127.0.0.1:{self.port}")
                             .replace("/tmp/", str(self.base)+"/").replace("/srv/", str(self.base)+"/")
                             .replace("/etc/nginx/mime.types", os.getenv("NGINX_MIME", "/etc/nginx/mime.types"))
                             .replace("/dev/stderr", "stderr").replace("/dev/stdout", str(self.base/"access.log")))
        self.launch()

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

    def get(self, url, method="GET"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            conn.request(method, url)
            res = conn.getresponse()
            self.assertEqual(res.getheader("X-Content-Type-Options"), "nosniff")
            return res.status, res.read().decode(), res.getheader("Location")
        finally:
            conn.close()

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
