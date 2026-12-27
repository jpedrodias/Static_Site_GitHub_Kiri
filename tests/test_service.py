"""Testes locais. Não requerem rede, root nem motor de contentores."""
from pathlib import Path
import json
import os
import unittest
from unittest.mock import patch, call
import tempfile
import sys
import types
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"config/manager"))
import publish
import project
import images


class Site(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.web = self.temp/"web"
        self.work = self.temp/"work"
        self.web.mkdir()
        self.work.mkdir()
        self.checkout("a")
        self.go()

    def checkout(self, name):
        revision = self.work/(name*40)
        self.public = revision/"public_html"
        self.public.mkdir(parents=True)
        (self.public/"index.html").write_text(name)
        (revision/"not_public.txt").write_text("private")
        (self.work/"current").unlink(missing_ok=True)
        (self.work/"current").symlink_to(revision.name)

    def go(self):
        return publish.publish(self.work,self.web,"./public_html")

    def index(self):
        return (self.web/"current/index.html").read_text()

    def test_subfolder_and_exclusions(self):
        self.checkout("b")
        for f in (".env",".git","deploy_key.cred","id_ed25519","file.pem","backup.sql","app.js"):
            (self.public/f).write_text("content")
        self.go()
        self.assertEqual(self.index(),"b")
        self.assertEqual({x.name for x in (self.web/"current").iterdir()},{"index.html","app.js"})

    def test_retention(self):
        for rev in "bcde":
            self.checkout(rev)
            (self.public/"routes.json").write_text("{}")
            publish.publish(self.work, self.web, "./public_html", keep=2)
        self.assertEqual(len(list(self.web.glob("r-*"))), 3)
        self.assertFalse((self.web/"current/routes.json").exists())
        self.assertEqual(self.index(), "e")

    def test_missing_and_recovery(self):
        self.checkout("b")
        (self.public/"index.html").unlink()
        with self.assertRaises(publish.Invalid):self.go()
        self.assertEqual(self.index(),"a")
        self.public.rmdir()
        with self.assertRaises(publish.Invalid):self.go()
        self.assertEqual(self.index(),"a")
        self.checkout("c")
        self.go()
        self.assertEqual(self.index(),"c")

    def test_no_symlinks(self):
        self.checkout("b")
        (self.public/"leak").symlink_to("../not_public.txt")
        with self.assertRaises(publish.Invalid):self.go()
        self.assertEqual(self.index(),"a")
        self.public.rename(self.public.parent/"real")
        self.public.symlink_to("real")
        with self.assertRaises(publish.Invalid):self.go()
        self.assertEqual(self.index(),"a")

    def test_no_keys(self):
        self.checkout("b")
        (self.public/"example.txt").write_text(" "*131070+"-----BEGIN OPENSSH "+"PRIVATE KEY-----")
        with self.assertRaises(publish.Invalid):self.go()
        self.assertEqual(self.index(),"a")

    def test_scope_and_validation(self):
        path = self.temp/"site.env"
        base = (project.ROOT/".env_example").read_text().replace("proprietario/projeto","example/site")
        def parse(value):
            path.write_text(value)
            return project.Project(project.read_env(path))
        cfg = parse(base)
        self.assertTrue(cfg.private)
        self.assertNotEqual(cfg.sid,parse(base.replace("PUBLISH_DIR=./public_html","PUBLISH_DIR=./")).sid)
        self.assertFalse(parse(base.replace("git@github.com:","https://github.com/")).private)
        for value in ("/etc","../private","./x/../../private","./.git","./a/**","./site;id"):
            with self.assertRaises(publish.Invalid):
                parse(base.replace("PUBLISH_DIR=./public_html","PUBLISH_DIR="+value))
        with self.assertRaises(project.Problem):
            parse(base.replace("git@github.com:", "https://user:token@github.com/"))

    def test_rollback(self):
        old = {"web":{"ref":"original"}}
        new = {"web":{"ref":"candidate"}}
        p = types.SimpleNamespace(store=self.temp/"images.json",env={"AUTO_ROLLBACK":"true"})
        project.save(p.store,{"current":old})
        with patch.object(images,"baseline",return_value={"http":{"main"}}), patch.object(images,"apply") as launch, \
             patch.object(images,"ready",side_effect=[False,True]):
            with self.assertRaises(project.Problem):
                images.deploy(p,{"current":old},new,True)
            self.assertEqual(launch.call_args_list,[call(p,new),call(p,old)])
        self.assertEqual(json.loads(p.store.read_text())["current"],old)

    def test_versions(self):
        releases=[dict(tag_name=t,draft=False,prerelease=False) for t in
                  ("v4.8.2","v4.8.12","v4.9.0","v5.0.0","v6.0.0-alpha")]
        with patch.object(images,"fetch",return_value=json.dumps(releases)):
            self.assertEqual(images.newest("sync","v4.8.1","patch"),"v4.8.12")
            self.assertEqual(images.newest("sync","v4.8.1","minor"),"v4.9.0")
            self.assertEqual(images.newest("sync","v4.8.1","stable"),"v5.0.0")


if __name__=="__main__":
    unittest.main(verbosity=2)
