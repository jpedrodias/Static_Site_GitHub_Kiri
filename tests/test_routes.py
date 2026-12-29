"""Compatibilidade, validação e isolamento das origens."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/manager"))
import images
import manage
import project
import publish
import render
import routes


def example():
    return routes.read_routes(project.ROOT / "routes.example.json")


def env():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "example"
        path.write_text((project.ROOT / ".env_example").read_text().replace("proprietario/projeto", "example/site"))
        return project.read_env(path)


def refs():
    return {k: {"ref": images.REMOTE[k] + ":" + v} for k, v in images.DEFAULT.items()}


class Routes(unittest.TestCase):
    def test_legacy(self):
        old = project.Project(env())
        self.assertEqual(old.services, {"sync", "publish", "web"})
        self.assertEqual(old.sid, project.ident("git@github.com:example/site.git\nmain\n./public_html"))
        self.assertEqual(old.web, project.ROOT / "repo" / old.sid / "web")
        new = project.Project(env(), example())
        for field in ("web", "git", "keys", "seed"):
            self.assertEqual(getattr(old, field), getattr(new, field))

    def test_invalid(self):
        for field, values in {
            "id": ["main", "docs", "A", "", "a\nweb", 1],
            "git_repo": ["https://foo:abc@github.com/a/b.git", "git@github.com:a/b.git\n", False],
            "path": ["/", "/docs", "/docs/", "/a/../", "/a/./", "/a//", "//a/", "/%2e/", "/x?a",
                     "/.x/", "a", "/x\";", "/x\\a", "/$env/", "/a\n/", "/a#/"],
            "git_branch": ["a..b", "b\"", "foo/.git", "test.lock"],
            "publish_dir": ["/", "../", "./.env", "./public/*"],
            "spa_mode": ["true", 1], "enabled": [0, None], "sync_interval": ["9s", False],
            "keep_previous": [True, -1, 0, 31], "extra": ["x"]
        }.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    doc = example()
                    doc["routes"][0][field] = value
                    with self.assertRaises((project.Problem, publish.Invalid)):
                        project.Project(env(), doc)

    def test_bad_document(self):
        for doc in ({"defaults": {}}, {"routes": [1]}, {"routes": [{}]}, {"routes": {}, "other": 1}):
            with self.assertRaises(project.Problem):
                project.Project(env(), doc)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "routes.json"
            for value in ('{"routes":[],"routes":[]}', 'null', '[]', '{'):
                path.write_text(value)
                with self.assertRaises(project.Problem):
                    routes.read_routes(path)
            link = path.with_suffix(".link")
            link.symlink_to(path)
            with self.assertRaises(project.Problem):
                routes.read_routes(link)

    def test_edit_and_inherit(self):
        doc = routes.change(None, "add", "new", dict(path="/extra", git_repo="https://github.com/x/y.git",
                                                    git_branch="prod", publish_dir="./"))
        p = project.Project(dict(env(), SPA_MODE="true"), doc)
        site = p.sites["new"]
        self.assertTrue(site.spa)
        self.assertEqual(site.interval, p.interval)
        self.assertEqual(site.path, "/extra/")
        off = routes.change(doc, "disable", "new")
        self.assertNotIn("sync-new", project.Project(env(), off).services)
        on = routes.change(off, "enable", "new")
        self.assertIn("sync-new", project.Project(env(), on).services)
        self.assertEqual(routes.change(on, "remove", "new"), {"routes": []})
        with patch.object(routes, "read_routes", return_value=None), self.assertRaises(project.Problem):
            routes.desired(p)

    def test_proxy_validation(self):
        proxy = dict(type="proxy", id="shop", path="/shop", upstream="http://10.2.0.4:80")
        git = dict(example()["routes"][0], type="git")
        for field, values in {
            "type": ["http", "git", True, None, {}],
            "upstream": ["", None, True, 1, "http://192.168.0.20", "http://172.32.0.2:1",
                         "https://10.1.2.3:443", "http://127.0.0.1:5000", "http://0.0.0.0:80",
                         "http://169.254.169.254:80", "http://example.org:8080", "http://8.8.8.8:80",
                         "http://10.0.0.1:0", "http://10.0.0.1:65536", "http://10.0.0.1:80/api/",
                         "http://u:p@10.0.0.1:80", "http://10.0.0.001:80", "http://10.0.0.256:80",
                         "http://10.0.0.1:80?x", "http://10.0.0.1:80#x", "http://10.0.0.1:80;\n",
                         "http://$host:80", "http://10.0.0.1:80; return 200"],
            "id": ["main", "about"], "path": ["/", "/about", "/shop/..", "/a/%2f"],
            "strip_prefix": [None, "true", 1], "enabled": [0, "false"],
            "spa_mode": [False], "keep_previous": [1], "sync_interval": ["60s"],
            "git_repo": [git["git_repo"]], "publish_dir": ["./"], "git_branch": ["main"]
        }.items():
            for value in values:
                row = dict(proxy, enabled=False)
                row[field] = value
                with self.subTest(field=field, value=value), self.assertRaises(project.Problem):
                    project.Project(env(), {"routes": [git, row]})
        for rows in ([proxy, dict(git, id="shop")], [proxy, dict(git, path="/shop/")],
                     [dict(git, upstream=proxy["upstream"])], [dict(git, strip_prefix=False)],
                     [dict(id="shop", type="proxy", path="/shop/")]):
            with self.assertRaises(project.Problem):
                project.Project(env(), {"routes": rows})

    def test_proxy_cli_and_snapshot(self):
        args = ["shop", "--type", "proxy", "--path", "/shop", "--upstream", "http://172.31.0.4:65535/"]
        key, values = manage.add_values(args)
        p = project.Project(env(), routes.change(None, "add", key, values))
        route = p.proxies[key]
        self.assertEqual((route.path, route.upstream), ("/shop/", "http://172.31.0.4:65535"))
        self.assertTrue(route.strip_prefix and route.enabled)
        self.assertEqual(routes.from_snapshot(routes.snapshot(p)).proxies, p.proxies)
        self.assertEqual(p.compose_text(refs()), project.Project(env()).compose_text(refs()))
        self.assertEqual(p.services, {"sync", "publish", "web"})
        with patch.object(routes, "read_routes", return_value=None), self.assertRaises(project.Problem):
            routes.desired(p)
        _, values = manage.add_values(args + ["--strip-prefix", "false", "--disabled"])
        self.assertIs(values["strip_prefix"], False)
        self.assertIs(values["enabled"], False)
        with patch.object(sys.stdin, "isatty", return_value=True), \
                patch("builtins.input", side_effect=["2", "/shop", args[-1], "n", "não"]):
            self.assertEqual(manage.add_values(["shop"]), (key, values))
        for invalid in (args+["--git-branch", "main"], ["shop", "--upstream", args[-1]]):
            with self.assertRaises(project.Problem):
                manage.add_values(invalid)

    def test_isolation(self):
        p = project.Project(env(), example())
        self.assertEqual(len(p.services), 11)
        self.assertEqual(len({s.git for s in p.enabled_sites}), 5)
        self.assertEqual(len({s.web for s in p.enabled_sites}), 5)
        text = p.compose_text(refs())
        self.assertEqual(text, project.Project(env(), routes.change(example(), "enable", "loja")).compose_text(refs()))
        self.assertEqual(text.count("ports:"), 1)
        self.assertEqual(text.count("network_mode: none"), 5)
        self.assertNotIn("docker.sock", text)
        for site in p.enabled_sites:
            sync = text.split("\n  sync"+site.suffix+":\n")[1].split("\n  publish")[0]
            self.assertEqual("/run/site-ssh" in sync, site.private)
            self.assertIn(render.relative(site.git)+":/git", sync)
            for other in p.enabled_sites:
                if other is not site:
                    self.assertNotIn(render.relative(other.keys), sync)
                    self.assertNotIn(render.relative(other.git), sync)
        self.assertNotIn("secrets", text.split("\n  web:")[1])

    @unittest.skipUnless(shutil.which("docker-compose"), "Requer o executável docker-compose v2")
    def test_compose(self):
        for count in (1, 5, 10, 20):
            rows = [dict(example()["routes"][0], id=f"repo{i}", path=f"/repo{i}/") for i in range(count-1)]
            p = project.Project(env(), {"routes": rows})
            result = subprocess.run(["docker-compose", "--env-file", "/dev/null", "-f", "-", "config", "--services"],
                                    cwd=project.ROOT, input=p.compose_text(refs()), text=True,
                                    capture_output=True, check=True)
            self.assertEqual(set(result.stdout.splitlines()), p.services)
            self.assertEqual(len(p.services), count * 2 + 1)


if __name__ == "__main__":
    unittest.main()
