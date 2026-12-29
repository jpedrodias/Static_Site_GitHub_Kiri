"""Integração opcional com imagens já disponíveis num motor de testes isolado."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import time
import unittest
import uuid

from test_routes import project, refs

ENGINE = os.environ.get("KIRI_TEST_ENGINE")
# Apenas os testes trocam o servidor remoto por repositórios locais. Nenhuma
# variável ou opção de produção permite configurar estes volumes.
DRIVER = """
import sys, runpy
from pathlib import Path
sys.path.insert(0, str(Path('config/manager').resolve()))
import project, render
project.Project.test_auth = lambda *a, **k: None
original = render.compose_text
def local(p, images):
    text = original(p, images)
    for site in p.enabled_sites:
        fixture = project.ROOT / 'fixtures' / site.key
        text = text.replace('GITSYNC_REPO: "' + site.repo + '"', 'GITSYNC_REPO: "file:///fixture"')
        point = '      - "' + render.relative(site.git) + ':/git"'
        text = text.replace(point, point + '\\n      - "' + str(fixture) + ':/fixture:ro"')
    return text
render.compose_text = local
runpy.run_path('config/manager/manage.py', run_name='__main__')
"""


@unittest.skipUnless(ENGINE in ("docker", "kiri"), "Definir KIRI_TEST_ENGINE apenas num motor de testes")
class Engine(unittest.TestCase):
    def command(self, *args, check=True):
        result = sp.run(args, cwd=self.base, capture_output=True, text=True, timeout=160,
                        env=dict(os.environ, HOME=str(self.base/"home")), stdin=sp.DEVNULL)
        if check and result.returncode:
            self.fail(str(args[-3:]) + "\n" + result.stdout + result.stderr)
        return result

    def manage(self, *args, check=True):
        return self.command(sys.executable, "-IB", "-c", DRIVER, *args, check=check)

    def commit(self, key, content):
        repo = self.base / "fixtures" / key
        if not repo.exists():
            repo.mkdir(parents=True)
            self.command("git", "-C", repo, "init", "-q", "-b", "main")
        (repo / "index.html").write_text(content)
        self.command("git", "-C", repo, "add", "index.html")
        self.command("git", "-C", repo, "-c", "user.email=test@example.com",
                     "-c", "user.name=Test", "commit", "-qm", "test")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        (self.base / "home").mkdir()
        (self.base / ".state").mkdir(mode=0o700)
        for name in ("manage.sh", "compose.yml"):
            shutil.copyfile(project.ROOT/name, self.base/name)
        shutil.copytree(project.ROOT/"config", self.base/"config",
                        ignore=shutil.ignore_patterns("nginx.conf", "sparse-checkout", "__pycache__"))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        name = "test-" + uuid.uuid4().hex[:10]
        self.unit = "static-web-" + name
        config = (project.ROOT/".env_example").read_text()
        for a, b in (("PROJECT_NAME=static-site", "PROJECT_NAME="+name),
                     ("git@github.com:proprietario/projeto.git", "https://github.com/example/home.git"),
                     ("BIND_IP=0.0.0.0", "BIND_IP=127.0.0.1"), ("HTTP_PORT=8080", f"HTTP_PORT={port}"),
                     ("PUBLISH_DIR=./public_html", "PUBLISH_DIR=./"), ("ENGINE=auto", "ENGINE="+ENGINE),
                     ("AUTO_UPDATE=true", "AUTO_UPDATE=false")):
            config = config.replace(a, b)
        (self.base/".env").write_text(config)
        current = refs()
        for entry in current.values():
            entry["tag"] = entry["ref"].split(":")[-1]
            entry["id"] = self.command(ENGINE, "image", "inspect", "-f", "{{.Id}}", entry["ref"]).stdout.strip()[7:]
        (self.base/".state/images.json").write_text(json.dumps({"current": current}))
        self.commit("main", "home")
        self.commit("about", "about")
        self.addCleanup(self.cleanup_project)

    def cleanup_project(self):
        self.command(ENGINE, "compose", "-p", self.unit, "down", "--remove-orphans", check=False)

    def wait_for(self, key, predicate, timeout=28):
        for _ in range(timeout):
            entry = json.loads(self.manage("status", key, "--json").stdout)["routes"][0]
            if predicate(entry):
                return entry
            time.sleep(1)
        self.fail(str(entry) + self.command(ENGINE, "compose", "logs", "--tail", "10").stdout)

    @unittest.skipUnless(os.environ.get("KIRI_TEST_NGINX"), "Indicar outra imagem Nginx local para o rollback")
    def test_image_rollback(self):
        self.manage("setup")
        path = self.base/".state/images.json"
        data = json.loads(path.read_text())
        ref = os.environ["KIRI_TEST_NGINX"]
        uid = self.command(ENGINE, "image", "inspect", "-f", "{{.Id}}", ref).stdout.strip()[7:]
        data["previous"] = dict(data["current"], web=dict(ref=ref, id=uid, tag=ref.split(":")[-1]))
        path.write_text(json.dumps(data))
        for expected in [uid, data["current"]["web"]["id"]]:
            self.manage("rollback")
            container = self.command(ENGINE, "compose", "ps", "-q", "web").stdout.strip()
            self.assertEqual(self.command(ENGINE, "inspect", "-f", "{{.Image}}", container).stdout.strip()
                             .removeprefix("sha256:"), expected)
            self.wait_for("main", lambda s: s["http"] == 200)

    def test_lifecycle(self):
        self.manage("setup")
        main = self.wait_for("main", lambda s: s["state"] == "ativa")
        time.sleep(1.1)
        self.manage("sync")
        self.wait_for("main", lambda s: s["last_sync"] > main["last_sync"] and
                      s["received"] == main["received"])
        before = self.command(ENGINE, "compose", "ps", "-q", "web", "sync", "publish").stdout.split()
        self.manage("add", "about", "--path", "/about/", "--git-repo", "git@github.com:example/about.git",
                    "--git-branch", "main", "--publish-dir", "./", "--sync-interval", "10s")
        first = self.wait_for("about", lambda s: s["state"] == "ativa")
        after = self.command(ENGINE, "compose", "ps", "-q", "web", "sync", "publish").stdout.split()
        self.assertEqual(set(before), set(after))
        self.assertEqual(len(after), 3)
        self.manage("doctor")
        self.manage("storage", "about")
        self.assertTrue(self.manage("public-key", "about").stdout.startswith("ssh-ed25519"))
        routefile = self.base/"routes.json"
        doc = json.loads(routefile.read_text())
        doc["routes"][0]["spa_mode"] = True
        routefile.write_text(json.dumps(doc))
        ids = set(self.command(ENGINE, "compose", "ps", "-q").stdout.split())
        self.manage("apply")
        self.assertEqual(ids, set(self.command(ENGINE, "compose", "ps", "-q").stdout.split()))
        self.commit("about", "")
        self.manage("sync", "about")
        self.wait_for("about", lambda s: s["received"] != first["received"] and
                      s["published"] == first["published"] and s["http"] == 200 and s["last_error"])
        self.wait_for("main", lambda s: s["state"] == "ativa")
        self.commit("about", "recovered")
        self.manage("sync-all")
        self.wait_for("about", lambda s: s["state"] == "ativa" and s["published"] != first["published"])
        git = self.base/"fixtures/about/.git"
        git.rename(git.with_name("unavailable"))
        try:
            self.manage("sync", "about")
            self.wait_for("about", lambda s: s["sync_failed"] and s["http"] == 200)
            self.wait_for("main", lambda s: s["state"] == "ativa")
        finally:
            git.with_name("unavailable").rename(git)
        self.manage("sync", "about")
        self.wait_for("about", lambda s: s["state"] == "ativa")
        initial = routefile.read_text()
        routefile.write_text('{"routes":[{}]}')
        self.assertNotEqual(self.manage("apply", check=False).returncode, 0)
        self.manage("restart")
        self.wait_for("about", lambda s: s["http"] == 200)
        routefile.write_text(initial)
        self.manage("disable", "about")
        self.wait_for("about", lambda s: s["state"] == "desativada" and s["http"] == 404)
        self.manage("enable", "about")
        self.wait_for("about", lambda s: s["state"] == "ativa")
        self.manage("remove", "about")
        self.assertEqual(len(json.loads(self.manage("status", "--json").stdout)["routes"]), 1)
        # A rota ativa é verificada pelo 308 local. Nunca consultar uma máquina da rede.
        ids = set(self.command(ENGINE, "compose", "ps", "-q").stdout.split())
        self.manage("add", "loja", "--type", "proxy", "--path", "/loja/",
                    "--upstream", "http://192.168.1.20:5000", "--disabled")
        self.wait_for("loja", lambda s: s["type"] == "proxy" and s["http"] == 404)
        self.manage("enable", "loja")
        self.manage("disable", "loja")
        self.wait_for("loja", lambda s: s["state"] == "desativada" and s["http"] == 404)
        self.manage("remove", "loja")
        self.assertEqual(ids, set(self.command(ENGINE, "compose", "ps", "-q").stdout.split()))
        self.manage("stop")
        self.manage("start")
        self.wait_for("main", lambda s: s["state"] == "ativa")
        self.manage("uninstall")
