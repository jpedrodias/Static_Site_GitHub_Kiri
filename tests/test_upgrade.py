"""Exercitar o gestor e o pacote reais sem contactar o GitHub ou um motor de produção."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess as sp
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from test_routes import env, project, refs, routes
import releases


def archive(changed=None, extra=None, prefix="site-main/"):
    files = {f: (project.ROOT/f).read_bytes() for f in releases.FILES}
    files["compose.yml"] = b"aviso de distribuicao"
    files.update(changed or {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as package:
        for name, value in files.items():
            package.writestr(prefix+name, value)
        if extra is not None:
            package.writestr(extra, b"extra")
    return buf.getvalue()


class Releases(unittest.TestCase):
    def test_sources(self):
        for args, end in [
            ([], "jpedrodias/Static_Site_GitHub_Kiri/zip/refs/heads/main"),
            (["--repo", "https://github.com/user/repo.git", "--branch", "release/app"],
             "user/repo/zip/refs/heads/release/app"),
            (["--repo", "user/fork"], "user/fork/zip/refs/heads/main"),
        ]:
            with patch.object(releases, "download", return_value=archive()) as get:
                package = releases.fetch(releases.arguments("check-upgrade", args))
                self.assertEqual(set(package), releases.FILES)
                get.assert_called_once_with("https://codeload.github.com/" + end)
        url = "https://example.org/app.zip"
        data = archive(prefix="")
        with patch.object(releases, "download", return_value=data) as get:
            releases.fetch(releases.arguments("upgrade", ["--zip", url, "--sha256", hashlib.sha256(data).hexdigest()]))
            get.assert_called_once_with(url)

    def test_bad_sources(self):
        for args in (["--repo", "https://someone:password@github.com/dono/site"],
                     ["--repo", "x/.."], ["--branch", "../other"],
                     ["--zip", "http://example.org/app.zip"], ["--zip", "file:///etc/passwd"]):
            with self.subTest(args=args), patch.object(releases, "download") as fetch:
                with self.assertRaises(project.Problem):
                    releases.fetch(releases.arguments("upgrade", args))
                fetch.assert_not_called()

    def test_unsafe_zip(self):
        link = zipfile.ZipInfo("site-main/link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for extra in ("../escape", "/absolute", "site-main/secrets/key", "site-main/.env",
                      "site-main/routes.json", "site-main/.state/lock", "site-main/a\\b", link):
            with self.subTest(extra=extra), self.assertRaises(project.Problem):
                releases.inspect_zip(archive(extra=extra))
        with patch.object(releases, "MAX_FILE", 128), self.assertRaises(project.Problem):
            releases.inspect_zip(archive())
        with self.assertRaises(project.Problem):
            releases.inspect_zip(b"invalid")
        with self.assertRaises(project.Problem):
            releases.inspect_zip(archive({"config/manager/project.py": "not valid Python!"}))


# O executável simulado responde apenas aos comandos usados no ensaio.
ENGINE = """#!/usr/bin/env python3
from pathlib import Path
import sys
args = sys.argv[1:]
with Path('calls').open('a') as log:
    print(' '.join(args), file=log)
if 'ps' in args:
    print(Path('services').read_text())
elif 'up' in args:
    for index in Path('repo').rglob('index.html'):
        bad = Path('fail-publish').exists() and '--force-recreate' not in args
        (index.parent.parent / '.status').write_text('Rejected' if bad else 'OK test')
    for folder in Path('repo').rglob('git'):
        (folder / 'sync-ok').touch()
elif 'run' in args and Path('fail-nginx').exists():
    sys.exit(1)
elif args[0] not in ('compose','info','run'):
    sys.exit(2)
"""


class Http(BaseHTTPRequestHandler):
    def do_GET(self):
        codes = {"/off/": 404, "/loja": 308, "/loja/": 502}
        self.send_response(codes.get(self.path, 200))
        self.end_headers()
        self.wfile.write(self.path.encode())

    def log_message(self, *args):
        pass


class Upgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root/".state"
        self.state.mkdir(mode=0o700)
        self.pkg = self.root/"app.zip"
        self.pkg.write_bytes(archive())
        for name in releases.FILES:
            target = self.root/name
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(project.ROOT/name, target)
            if name.endswith(".sh"):
                target.chmod(0o755)
        for engine in ("docker", "kiri"):
            cli = self.root/engine
            cli.write_text(ENGINE)
            cli.chmod(0o755)
        http = HTTPServer(("127.0.0.1", 0), Http)
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        threading.Thread(target=http.serve_forever, kwargs={"poll_interval": .05}, daemon=True).start()
        self.config = dict(env(), ENGINE="docker", BIND_IP="127.0.0.1", HTTP_PORT=str(http.server_port),
                           AUTO_UPDATE="false", GIT_REPO="https://github.com/sample/main.git")
        self.script = self.root/"config/manager/publish.py"
        self.script.write_text(self.script.read_text()+"\n# versão instalada\n")
        self.previous = self.script.read_bytes()
        (self.root/"secrets").mkdir()
        (self.root/"secrets/test").write_text("privado")
        self.setup_project()

    def setup_project(self, legacy=False):
        doc = {"routes": []}
        if not legacy:
            for key in ("docs", "off"):
                doc["routes"].append(dict(id=key, path=f"/{key}/", enabled=key != "off",
                                          git_repo=f"https://github.com/sample/{key}.git",
                                          git_branch="main", publish_dir="./"))
            project.save(self.root/"routes.json", doc)
        else:
            (self.root/"routes.json").unlink(missing_ok=True)
        p = project.Project(self.config, doc)
        project.save(self.state/"settings.json", self.config if legacy else routes.snapshot(p))
        project.save(self.state/"images.json", {"current": refs()})
        (self.root/".env").write_text("".join(f"{k}={v}\n" for k,v in self.config.items()))
        (self.root/"compose.yml").write_text("# Gerido por ./manage.sh\n# composição original\n")
        (self.root/"services").write_text("\n".join(sorted(p.services)))
        for site in p.enabled_sites:
            path = self.root/site.web.relative_to(project.ROOT)/"current"
            path.mkdir(parents=True, exist_ok=True)
            (path/"index.html").write_text(site.path)

    def run_cli(self, *args, external=False, ok=True):
        cmd = ([sys.executable, "-IB", project.ROOT/"config/manager/manage.py"]
               if external else ["./manage.sh"])
        result = sp.run([*cmd, *args], cwd=self.root, text=True, capture_output=True, timeout=30,
                        env=dict(os.environ, HOME=str(self.root), PATH=str(self.root)+":/usr/bin:/bin"))
        self.assertEqual(result.returncode == 0, ok, result.stdout+result.stderr)
        return result.stdout + result.stderr

    def protected(self):
        return {f: (self.root/f).read_bytes() for f in (".env", "routes.json", "secrets/test",
                ".state/images.json", "compose.yml", ".state/settings.json") if (self.root/f).exists()}

    def test_check_is_read_only(self):
        marker = self.root/"executed"
        self.pkg.write_bytes(archive({"config/manager/upgrade.py": "open('executed','w').close()"}))
        before = self.protected()
        self.assertIn("publish.py", self.run_cli("check-upgrade", "--zip", self.pkg))
        self.assertFalse(marker.exists())
        self.assertEqual(before, self.protected())
        self.assertFalse((self.root/"calls").exists())
        self.assertFalse((self.state/"lock").exists())
        self.assertEqual(self.previous, self.script.read_bytes())
        self.assertIn("SHA-256", self.run_cli("upgrade", "--zip", self.pkg, "--sha256", "0"*64, ok=False))
        self.assertFalse(marker.exists())

    def test_proxy_unavailable_during_upgrade(self):
        self.run_cli("add", "loja", "--path", "/loja/", "--type", "proxy",
                     "--upstream", "http://192.168.1.20:5000")
        self.assertIn("proxy", self.run_cli("routes"))
        self.assertIn("proxy", self.run_cli("plan"))
        data = json.loads(self.run_cli("status", "loja", "--json"))["routes"][0]
        self.assertEqual((data["type"], data["state"], data["http"]), ("proxy", "indisponível", 502))
        self.assertIn("proxy HTTP 502", self.run_cli("doctor", "loja", ok=False))
        for command in ("sync", "public-key", "test-auth", "storage"):
            self.assertIn("só se aplica a origens Git", self.run_cli(command, "loja", ok=False))
        self.run_cli("logs", "loja")
        self.run_cli("sync-all")
        calls = (self.root/"calls").read_text()
        self.assertIn("logs -f --tail 100 web", calls)
        self.assertNotIn("sync-loja", calls)
        self.assertNotIn("publish-loja", calls)
        self.assertIn("Aplicação atualizada", self.run_cli("upgrade", "--zip", self.pkg))
        self.run_cli("rollback-upgrade")
        self.run_cli("remove", "loja")
        self.assertNotIn("loja", self.run_cli("routes"))

    def test_upgrade_rollback(self):
        before = self.protected()
        self.assertIn("Aplicação atualizada", self.run_cli("upgrade", "--zip", self.pkg))
        self.assertIn("já corresponde", self.run_cli("upgrade", "--zip", self.pkg))
        self.assertTrue((self.state/"upgrade-previous.json").is_file())
        self.assertNotEqual(self.previous, self.script.read_bytes())
        for f in (".env", "routes.json", "secrets/test", ".state/images.json"):
            self.assertEqual(before[f], (self.root/f).read_bytes())
        self.run_cli("rollback-upgrade")
        self.assertEqual(self.previous, self.script.read_bytes())
        self.assertEqual(before, self.protected())
        self.assertFalse((self.state/"upgrade-previous.json").exists())
        self.run_cli("rollback-upgrade", ok=False)

    def test_external_legacy_and_kiri(self):
        self.config["ENGINE"] = "kiri"
        self.setup_project(legacy=True)
        for file in ("upgrade.py", "releases.py", "deployment.py"):
            (self.root/"config/manager"/file).unlink()
        before = self.protected()
        self.assertIn("Migrar", self.run_cli("check-upgrade", "--zip", self.pkg, external=True))
        self.run_cli("upgrade", "--zip", self.pkg, external=True)
        self.assertEqual(json.loads((self.state/"settings.json").read_text())["_format"], 2)
        self.run_cli("rollback-upgrade")
        self.assertEqual(before, self.protected())
        self.assertFalse((self.root/"config/manager/upgrade.py").exists())

    def test_recovery_on_failure(self):
        before = self.protected()
        (self.root/"fail-nginx").touch()
        self.assertIn("repostos", self.run_cli("upgrade", "--zip", self.pkg, ok=False))
        self.assertEqual(before, self.protected())
        self.assertEqual(self.previous, self.script.read_bytes())
        self.assertFalse((self.state/"upgrade-pending.json").exists())
        self.assertFalse((self.state/"upgrade-previous.json").exists())
        (self.root/"fail-nginx").unlink()
        self.run_cli("upgrade", "--zip", self.pkg)
        self.script.write_text(self.script.read_text()+"\n# edição local\n")
        self.assertIn("alterações posteriores", self.run_cli("rollback-upgrade", ok=False))
        self.script.write_text("# módulo danificado\n")
        self.assertIn("alterações posteriores", self.run_cli("rollback-upgrade", external=True, ok=False))

    def test_pending_changes_lock_and_links(self):
        import fcntl
        with (self.state/"lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("operação", self.run_cli("upgrade", "--zip", self.pkg, ok=False))
        self.script.unlink()
        self.script.symlink_to(self.root/"secrets/test")
        self.assertIn("permissões", self.run_cli("upgrade", "--zip", self.pkg, ok=False))
        self.assertIn("permissões", self.run_cli("upgrade", "--zip", self.pkg, external=True, ok=False))
        self.assertEqual((self.root/"secrets/test").read_text(), "privado")
        (self.root/"routes.json").write_text('{"routes":[]}')
        self.assertIn("pendentes", self.run_cli("upgrade", "--zip", self.pkg, external=True, ok=False))
        self.assertFalse((self.root/"calls").exists())

    def test_interrupted_transaction(self):
        before = self.protected()
        self.run_cli("upgrade", "--zip", self.pkg)
        (self.state/"upgrade-previous.json").rename(self.state/"upgrade-pending.json")
        self.script.write_text("# módulo incompleto\n")
        self.assertIn("recuperada", self.run_cli("upgrade", "--zip", self.pkg, external=True, ok=False))
        self.assertFalse((self.state/"upgrade-pending.json").exists())
        self.assertEqual(self.previous, self.script.read_bytes())
        self.assertEqual(before, self.protected())

    def test_bad_publisher_even_if_http_is_ok(self):
        before = self.protected()
        (self.root/"fail-publish").touch()
        result = self.run_cli("upgrade", "--zip", self.pkg, ok=False)
        self.assertIn("publicador", result)
        self.assertIn("repostos", result)
        self.assertEqual(before, self.protected())
        self.assertEqual(self.previous, self.script.read_bytes())

    def test_invalid_backup(self):
        (self.state/"upgrade-previous.json").write_text('{"files":null}')
        result = self.run_cli("rollback-upgrade", ok=False)
        self.assertIn("Cópia inválida", result)
        self.assertFalse((self.root/"calls").exists())
