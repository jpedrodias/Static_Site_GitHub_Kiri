"""Obter e inspecionar distribuições da aplicação sem importar código do pacote."""
import argparse
import hashlib
import http.client
import io
import re
import stat
import subprocess as sp
import urllib.parse
import urllib.request
import zipfile
import zlib
from pathlib import Path

from project import BASE_ENV, Problem

DEFAULT_REPO = "jpedrodias/Static_Site_GitHub_Kiri"
MAX_ZIP = 16 * 1024 * 1024
MAX_FILE = 1024 * 1024
MAX_TOTAL = 8 * MAX_FILE
# Só estes ficheiros da distribuição têm destino na instalação ativa.
FILES = frozenset("""
manage.sh config/compose.yml.in config/nginx/nginx.conf.in
config/git-sync/askpass.sh config/git-sync/known_hosts config/git-sync/observe.sh
config/manager/manage.py config/manager/project.py config/manager/routes.py
config/manager/render.py config/manager/deployment.py config/manager/diagnostics.py
config/manager/publish.py config/manager/images.py config/manager/schedule.py
config/manager/releases.py config/manager/upgrade.py
""".split())


def arguments(action, args):
    parser = argparse.ArgumentParser(prog="./manage.sh " + action, allow_abbrev=False, add_help=False)
    parser.add_argument("-h", "--help", action="help", help="Mostrar opções.")
    if action != "rollback-upgrade":
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--repo", help="Repositório público GitHub, por omissão " + DEFAULT_REPO)
        group.add_argument("--zip", help="Caminho local ou URL HTTPS de um ZIP de confiança.")
        parser.add_argument("--branch", help="Branch da aplicação, por omissão main.")
        parser.add_argument("--sha256", help="Exigir este SHA-256 do ZIP antes de o abrir.")
    opt = parser.parse_args(args)
    if action != "rollback-upgrade":
        if opt.zip is not None and opt.branch is not None:
            parser.error("--branch só se aplica a repositórios.")
        if opt.sha256 is not None and not re.fullmatch("[A-Fa-f0-9]{64}", opt.sha256):
            parser.error("Indique 64 algarismos hexadecimais em --sha256.")
    return opt


def github(repo, branch):
    repo = DEFAULT_REPO if repo is None else repo
    repo = repo.removeprefix("https://github.com/").removesuffix("/").removesuffix(".git")
    branch = "main" if branch is None else branch
    if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]*/[a-zA-Z0-9_.-]+", repo)
            or repo.split("/")[1] in (".", "..") or len(repo) > 256):
        raise Problem("Use dono/projeto ou https://github.com/dono/projeto, sem credenciais.")
    if (not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*(/[a-zA-Z0-9_][a-zA-Z0-9_.-]*)*", branch)
            or ".." in branch or branch.endswith(".") or len(branch) > 255):
        raise Problem("Branch da aplicação inválida.")
    return f"https://codeload.github.com/{repo}/zip/refs/heads/{branch}"


def https(url):
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.fragment or "\\" in url or any(ord(c) <= 32 for c in url)):
        raise Problem("Use um endereço HTTPS sem credenciais nem fragmentos.")
    return url


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, https(newurl))


def download(url):
    request = urllib.request.Request(https(url), headers={"User-Agent": "static-site-upgrade/1"})
    try:
        with urllib.request.build_opener(SecureRedirect()).open(request, timeout=30) as reply:
            https(reply.geturl())
            return reply.read(MAX_ZIP + 1)
    except (OSError, EOFError, http.client.HTTPException) as exc:
        raise Problem("Falha ao obter o ZIP. Verifique a rede, o endereço e a branch.") from exc


def fetch(opt):
    if opt.zip is None:
        source = github(opt.repo, opt.branch)
        print("Origem", source)
        data = download(source)
    elif urllib.parse.urlsplit(opt.zip).scheme:
        https(opt.zip)
        print("ZIP por HTTPS de", urllib.parse.urlsplit(opt.zip).hostname)
        data = download(opt.zip)
    else:
        path = Path(opt.zip)
        if not path.is_file():
            raise Problem("Indique um ficheiro ZIP local existente.")
        with path.open("rb") as stream:
            data = stream.read(MAX_ZIP + 1)
    if len(data) > MAX_ZIP:
        raise Problem("O ZIP excede 16 MiB.")
    digest = hashlib.sha256(data).hexdigest()
    print("SHA-256 do ZIP", digest)
    if opt.sha256 is not None and opt.sha256.lower() != digest:
        raise Problem("O SHA-256 do ZIP não corresponde ao indicado.")
    return inspect_zip(data)


def inspect_zip(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            entries = {}
            total = 0
            if len(package.infolist()) > 512:
                raise Problem("Demasiadas entradas no ZIP.")
            for entry in package.infolist():
                name = entry.filename.rstrip("/")
                kind = stat.S_IFMT(entry.external_attr >> 16)
                if (entry.orig_filename != entry.filename or "\\" in name or ":" in name
                        or any(part in ("", ".", "..") for part in name.split("/"))
                        or kind not in (0, stat.S_IFREG, stat.S_IFDIR) or entry.flag_bits & 1
                        or name in entries):
                    raise Problem("Entrada insegura ou repetida no ZIP.")
                total += entry.file_size
                if total > MAX_TOTAL or entry.file_size > MAX_FILE:
                    raise Problem("O conteúdo do ZIP ultrapassa os limites permitidos.")
                entries[name] = entry
            prefixes = [s.removesuffix("manage.sh") for s in entries if s == "manage.sh" or
                        (s.count("/") == 1 and s.endswith("/manage.sh"))]
            if len(prefixes) != 1:
                raise Problem("É necessária uma única aplicação com manage.sh no ZIP.")
            prefix = prefixes[0]
            if any(not s.startswith(prefix) and s != prefix.rstrip("/") for s in entries):
                raise Problem("O ZIP contém ficheiros fora da pasta da aplicação.")
            paths = {s[len(prefix):] for s in entries if s.startswith(prefix)}
            if any(s.split("/")[0] in {".env", "routes.json", ".state", "secrets", "repo", ".git"}
                   for s in paths):
                raise Problem("O ZIP contém dados locais. Use uma distribuição limpa.")
            if not FILES <= paths:
                if "config/manager/upgrade.py" not in paths:
                    raise Problem("A origem não inclui o gestor de atualizações. Selecione uma branch "
                                  "ou um ZIP que já inclua o comando upgrade.")
                raise Problem("Versão incompatível. Faltam " + ", ".join(sorted(FILES - paths)))
            if any(s.startswith("config/") and s not in FILES and not entries[prefix+s].is_dir()
                   for s in paths):
                raise Problem("O pacote inclui componentes de configuração não reconhecidos.")
            if package.testzip() is not None:
                raise Problem("Falha na verificação de integridade do ZIP.")
            result = {}
            for name in sorted(FILES):
                text = package.read(entries[prefix+name]).decode("utf-8").replace("\r\n", "\n")
                validate(name, text)
                result[name] = text
            return result
    except (zipfile.BadZipFile, UnicodeError, NotImplementedError, zlib.error, EOFError) as exc:
        raise Problem("ZIP inválido, danificado ou com formato não suportado.") from exc


def validate(name, text):
    if not text.strip() or "\0" in text:
        raise Problem("Conteúdo inválido em " + name)
    if name.endswith(".py"):
        try:
            compile(text, name, "exec")
        except (SyntaxError, ValueError, RecursionError) as exc:
            raise Problem("Código Python incompatível em " + name) from exc
    if name.endswith(".sh"):
        if sp.run(["/bin/sh", "-n"], input=text, text=True, env=BASE_ENV,
                  capture_output=True, timeout=10).returncode:
            raise Problem("Sintaxe shell inválida em " + name)
    if name == "config/compose.yml.in" and text.count("# @SOURCE@\n") != 2:
        raise Problem("Modelo Compose incompatível.")
    if name == "config/nginx/nginx.conf.in" and text.count("@LOCATIONS@") != 1:
        raise Problem("Modelo Nginx incompatível.")
