"""Construir a distribuição a partir de uma lista fechada de ficheiros públicos."""
import json
from pathlib import Path
import re
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NAME = "Static_Site_GitHub_Kiri"
FILES = """
.env_example .gitattributes .gitignore AGENTS.md LICENSE README.md
README_Proxmox_LXC_Debian_Kiri.md compose.yml manage.sh routes.example.json
config/compose.yml.in config/nginx/nginx.conf.in
config/git-sync/askpass.sh config/git-sync/known_hosts config/git-sync/observe.sh
config/manager/deployment.py config/manager/diagnostics.py config/manager/images.py
config/manager/manage.py config/manager/project.py config/manager/publish.py
config/manager/render.py config/manager/routes.py config/manager/schedule.py
config/manager/releases.py config/manager/upgrade.py
tests/test_deployment.py tests/test_diagnostics.py tests/test_engine.py
tests/test_integration.py tests/test_routes.py tests/test_service.py tests/test_upgrade.py tools/package.py
""".split()


def source(name):
    file = ROOT / name
    if file.resolve() != file or not file.is_file():
        raise ValueError(f"Ficheiro de distribuição inválido em {name}")
    content = file.read_bytes().replace(b"\r\n", b"\n")
    if re.search(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|github_pat_[A-Za-z0-9_]{20}|gh[pousr]_[A-Za-z0-9]{20}", content):
        raise ValueError(f"Possível segredo em {name}")
    if name == "compose.yml" and (b"STATIC_SITE_SETUP_REQUIRED" not in content or b"volumes:" in content):
        raise ValueError("É necessário o compose.yml inicial.")
    if name == ".env_example" and b"\nGIT_REPO=git@github.com:proprietario/projeto.git\n" not in content:
        raise ValueError("O .env_example deve usar a origem fictícia.")
    if name == "routes.example.json":
        for row in json.loads(content)["routes"]:
            if row.get("type") == "proxy":
                if row.get("enabled") is not False or row.get("upstream") != "http://192.168.1.20:5000":
                    raise ValueError("O proxy de exemplo deve ser fictício e estar desativado.")
            elif not row["git_repo"].startswith(("git@github.com:utilizador/", "https://github.com/utilizador/")):
                raise ValueError("Use apenas repositórios fictícios no exemplo.")
    return content


def build():
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        archive = Path(folder) / (NAME + ".zip")
        with zipfile.ZipFile(archive, "w") as package:
            for name in sorted(FILES):
                info = zipfile.ZipInfo(NAME + "/" + name)
                info.create_system = 3
                info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
                package.writestr(info, source(name), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        with zipfile.ZipFile(archive) as package:
            if package.testzip() is not None or len(package.namelist()) != len(set(FILES)):
                raise ValueError("Distribuição inválida.")
        archive.replace(ROOT / archive.name)
        print(f"{archive.name} verificado com {len(FILES)} ficheiros.")


if __name__ == "__main__":
    build()
