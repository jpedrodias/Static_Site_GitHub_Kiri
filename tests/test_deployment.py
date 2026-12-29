"""Aplicação, migração, alterações incrementais e reposição de imagens."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_routes import env, example, project, render, routes, images, refs
import deployment


class Deployment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        state = self.root/".state"
        state.mkdir()
        (state/"nginx").mkdir()
        for module, key, value in (
            (deployment, "STATE", state), (deployment, "ROOT", self.root),
            (deployment, "JOURNAL", state/"transaction.json"),
            (routes, "SAVED", state/"settings.json"), (routes, "FILE", self.root/"routes.json"),
            (render, "NGINX", state/"nginx/nginx.conf"), (render, "COMPOSE", self.root/"compose.yml"),
        ):
            self.enter(module, key, value)
        self.enter(deployment, "SAVED_FILES", (render.COMPOSE, render.NGINX, routes.SAVED))
        self.old = project.Project(env(), example())
        render.NGINX.write_text(render.nginx_text(self.old))
        render.COMPOSE.write_text(self.old.compose_text(refs()))
        project.save(routes.SAVED, routes.snapshot(self.old))

    def enter(self, module, key, value):
        ctx = patch.object(module, key, value)
        self.addCleanup(ctx.stop)
        ctx.start()

    def test_migration(self):
        settings = env()
        settings["ENGINE"] = "docker"
        project.save(routes.SAVED, settings)
        legacy = routes.installed()
        candidate = project.Project(settings, example())
        self.assertTrue(legacy.legacy)
        self.assertEqual(legacy.sid, candidate.sid)
        self.assertEqual(legacy.keys, candidate.keys)
        self.assertEqual(legacy.seed, candidate.seed)
        self.assertEqual(deployment.changes(candidate, legacy)[1], {"web", "sync", "publish"})
        project.save(routes.SAVED, routes.snapshot(candidate))
        migrated = routes.installed()
        self.assertFalse(migrated.legacy)
        self.assertEqual(migrated.services, candidate.services)

    def test_changes(self):
        for field, value, expected in (("sync_interval", "2h", {"sync-about"}),
                                       ("keep_previous", 5, {"publish-about"}),
                                       ("spa_mode", True, set()), ("path", "/novo/", set()),
                                       ("git_branch", "feature", {"sync-about", "publish-about"})):
            with self.subTest(field=field):
                doc = example()
                doc["routes"][0][field] = value
                candidate = project.Project(env(), doc)
                add, modify, remove, reload = deployment.changes(candidate, self.old)
                self.assertEqual(modify, expected)
                self.assertFalse(add or remove)
                self.assertEqual(reload, field in ("spa_mode", "path", "git_branch"))
        disabled = project.Project(env(), routes.change(example(), "disable", "about"))
        self.assertEqual(deployment.changes(disabled, self.old)[2], {"sync-about", "publish-about"})

    def test_proxy_changes(self):
        on = project.Project(env(), routes.change(example(), "enable", "loja"))
        self.assertEqual(deployment.changes(on, self.old), (set(), set(), set(), True))
        render.NGINX.write_text(render.nginx_text(on))
        for field, value in (("upstream", "http://10.1.2.3:8000"), ("strip_prefix", False),
                             ("path", "/vendas/"), ("enabled", False)):
            doc = routes.change(example(), "enable", "loja")
            doc["routes"][-1][field] = value
            new = project.Project(env(), doc)
            self.assertEqual(deployment.changes(new, on), (set(), set(), set(), True))
        doc = routes.change(example(), "remove", "loja")
        doc["routes"][0] = dict(id="about", type="proxy", upstream="http://10.0.0.1:80", path="/about/")
        switched = project.Project(env(), doc)
        pair = {"sync-about", "publish-about"}
        self.assertEqual(deployment.changes(switched, on), (set(), set(), pair, True))
        self.assertEqual(deployment.changes(on, switched)[:3], (pair, set(), set()))

    def test_proxy_checks_are_local(self):
        for enabled, code in ((True, 308), (False, 404)):
            p = project.Project(env(), routes.change(example(), "enable" if enabled else "disable", "loja"))
            with patch.object(images, "running", return_value=p.services), \
                    patch.object(images, "probes", return_value={"main": 200}), \
                    patch.object(images, "http_status", return_value=code) as http:
                deployment.verify(p, {"main"}, p.services, None, seconds=0)
                paths = [call.args[1] for call in http.call_args_list]
                self.assertEqual(paths, ["/loja"] if enabled else ["/loja", "/loja/"])
                http.return_value = 200
                with self.assertRaises(project.Problem):
                    deployment.verify(p, {"main"}, p.services, None, seconds=0)

    def test_recover_after_interruption(self):
        old_text = render.COMPOSE.read_text()
        new = project.Project(env(), routes.change(example(), "disable", "about"))
        with patch.object(images, "running", return_value=self.old.services), \
                patch.object(project.Project, "compose") as command:
            deployment.capture(new, self.old, "candidate", True)
            render.COMPOSE.write_text("changed")
            render.NGINX.write_text("changed")
            routes.FILE.write_text("changed")
            project.save(routes.SAVED, routes.snapshot(new))
            deployment.recover()
            self.assertTrue(command.called)
            self.assertEqual(render.COMPOSE.read_text(), old_text)
            self.assertEqual(render.NGINX.read_text(), render.nginx_text(self.old))
            self.assertEqual(routes.installed().services, self.old.services)
            self.assertFalse(routes.FILE.exists())
            self.assertFalse(deployment.JOURNAL.exists())

    def test_invalid_candidate(self):
        before = [f.read_bytes() for f in deployment.SAVED_FILES]
        with patch.object(project.Project, "engine_check"), patch.object(render, "prepare"), \
                patch.object(images, "get_state", return_value={"current": refs()}), \
                patch.object(images, "probes", return_value={}), patch.object(project.Project, "compose"), \
                patch.object(deployment, "test_nginx", side_effect=project.Problem("nginx -t")):
            with self.assertRaises(project.Problem):
                deployment.install(self.old, self.old)
        self.assertEqual(before, [f.read_bytes() for f in deployment.SAVED_FILES])

    def test_bad_replacement(self):
        site = self.old.sites["about"]
        site.git = self.root/"git"
        site.web = self.root/"web"
        (site.git/"work").mkdir(parents=True)
        (site.git/"work/current").symlink_to("b"*40)
        (site.git/"sync-ok").touch()
        (site.web/("r-"+"a"*40)).mkdir(parents=True)
        (site.web/"current").symlink_to("r-"+"a"*40)
        (site.web/"current/index.html").write_text("antigo")
        with self.assertRaises(project.Problem):
            deployment.wait_replacements([site], 0, seconds=0)
        self.assertEqual((site.web/"current/index.html").read_text(), "antigo")

    def test_failed_activation(self):
        before = [f.read_bytes() for f in deployment.SAVED_FILES]
        doc = routes.change(example(), "disable", "about")
        new = project.Project(env(), doc)
        with patch.object(project.Project, "engine_check"), patch.object(render, "prepare"), \
                patch.object(images, "get_state", return_value={"current": refs()}), \
                patch.object(images, "probes", return_value={"main": 200}), \
                patch.object(images, "running", return_value=self.old.services), \
                patch.object(project.Project, "compose"), patch.object(deployment, "test_nginx"), \
                patch.object(deployment, "verify", side_effect=project.Problem("HTTP")):
            with self.assertRaises(project.Problem):
                deployment.install(new, self.old, editing=True)
        self.assertEqual(before, [f.read_bytes() for f in deployment.SAVED_FILES])
        self.assertFalse(routes.FILE.exists())
        self.assertFalse(deployment.JOURNAL.exists())

    def test_previous_failures(self):
        before = {"running": self.old.services, "http": {"main", "docs"}, "sync": set()}
        with patch.object(images, "running", return_value=self.old.services), \
                patch.object(images, "http_status", return_value=404), \
                patch.object(images.time, "sleep"), \
                patch.object(images, "probes", return_value={"main": 200, "docs": 200, "about": 503}):
            self.assertTrue(images.ready(self.old, refs(), before=before))
            before["http"].add("about")
            with patch.object(images.time, "monotonic", side_effect=[0, 1, 200]):
                self.assertFalse(images.ready(self.old, refs(), before=before))

    def test_one_pull_per_family(self):
        p = self.old
        with patch.object(images, "get_state", return_value={"current": {
                k: dict(ref=k, tag=v) for k, v in images.DEFAULT.items()}}), \
                patch.object(images, "newest", side_effect=lambda role, tag, policy: tag), \
                patch.object(images, "pin", side_effect=lambda p, role, tag: dict(ref=role)) as pin:
            images.update(p, "check-updates")
            self.assertEqual(pin.call_count, 3)


if __name__ == "__main__":
    unittest.main()
