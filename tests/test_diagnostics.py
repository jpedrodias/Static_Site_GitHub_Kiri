"""Medição de disco sem seguir ligações e distinção entre consulta e publicação."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_routes import env, project
import diagnostics


class Diagnostic(unittest.TestCase):
    def test_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"site").mkdir()
            (root/"site/a").write_bytes(b"public")
            (root/"outside").write_bytes(b"private"*10000)
            (root/"site/link").symlink_to(root/"outside")
            self.assertLess(diagnostics.usage(root/"site"), (root/"outside").stat().st_size)

    def test_sync(self):
        config = env()
        with tempfile.TemporaryDirectory() as tmp, patch.object(project, "ROOT", Path(tmp)):
            site = project.Project(config)
            (site.git/"work").mkdir(parents=True)
            site.web.mkdir()
            (site.git/"work/current").symlink_to("a"*40)
            (site.web/"current").symlink_to("r-"+"a"*40)
            (site.web/".status").write_text("OK " + "a"*40)
            (site.git/"synced").touch()
            self.assertEqual(diagnostics.row(site, 200, site.services)["state"], "ativa")
            (site.git/"sync-error").write_text("Falha de rede.")
            import os
            os.utime(site.git/"synced", (1, 1))
            status = diagnostics.row(site, 200, site.services)
            self.assertTrue(status["sync_failed"])
            self.assertEqual(status["state"], "degradada")
            (site.git/"sync-ok").touch()
            status = diagnostics.row(site, 200, site.services)
            self.assertEqual(status["state"], "ativa")
            self.assertEqual(status["last_error"], "Falha de rede.")
