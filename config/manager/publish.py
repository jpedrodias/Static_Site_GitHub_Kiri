"""Publica a árvore estática de uma revisão completa. Sem Git, credenciais ou rede."""
import os
import re
import shutil
import signal
import sys
import stat
import tempfile
import time
from pathlib import Path

DIR = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
BAD_EXT = (".key", ".pem", ".p12", ".pfx", ".kdbx", ".sql", ".bak", ".env",
           ".cred", ".conf", ".orig", ".swp", ".log", "~")
DENIED = {"id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "known_hosts", "authorized_keys",
          "credentials", "credentials.json", "deploy_key", "secrets", "secrets.json",
          "compose.yml", "compose.yaml", "docker-compose.yml", "docker-compose.yaml",
          "dockerfile", "manage.sh", "routes.json", "unlock.bin", "web.config", "htpasswd"}
PRIVATE = re.compile(rb"-----BEGIN (?:[A-Z0-9 ]{1,60} )?PRIVATE KEY-----")


class Invalid(Exception):
    pass


def components(value):
    clean = value.removeprefix("./").removesuffix("/")
    if value in (".", "./"):
        return ()
    parts = clean.split("/")
    if any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", p) for p in parts):
        raise Invalid("PUBLISH_DIR inválido. Use ./ ou uma pasta relativa, por exemplo ./public_html.")
    return tuple(parts)


def revision(root):
    # A localização física é uma decisão do git-sync. Só dependemos da ligação
    # relativa e do identificador da revisão no final do destino.
    target = os.readlink(root / "current")
    path = Path(target)
    if path.is_absolute() or ".." in path.parts or not SHA.fullmatch(path.name):
        raise Invalid("ligação current inválida")
    return path


def open_dir(root, parts):
    fd = os.open(root, DIR)
    try:
        for name in parts:
            child = os.open(name, DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def copy_public(src_fd, out):
    # Nunca seguimos ligações fornecidas pelo repositório, mesmo em subpastas.
    for name in os.listdir(src_fd):
        lower = name.lower()
        if lower.startswith(".") or lower in DENIED or lower.endswith(BAD_EXT):
            continue
        info = os.stat(name, dir_fd=src_fd, follow_symlinks=False)
        dest = out / name
        if stat.S_ISDIR(info.st_mode):
            dest.mkdir()
            child = os.open(name, DIR, dir_fd=src_fd)
            try:
                copy_public(child, dest)
            finally:
                os.close(child)
        elif stat.S_ISREG(info.st_mode):
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=src_fd)
            with os.fdopen(fd, "rb") as source, dest.open("xb") as target:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise Invalid("ficheiro não regular")
                tail = b""
                while chunk := source.read(131072):
                    sample = tail + chunk
                    if PRIVATE.search(sample):
                        raise Invalid("detetada uma chave privada no conteúdo")
                    target.write(chunk)
                    tail = chunk[-128:]
                if target.tell() != info.st_size:
                    raise Invalid("ficheiro alterado durante a cópia")
        else:
            raise Invalid("ligação simbólica ou ficheiro especial na pasta pública")


def publish(work, web, folder, keep=1):
    rev = revision(work)
    relative = components(folder)
    name = "r-" + rev.name
    active = web / "current"
    if active.is_symlink() and os.readlink(active) == name and (active / "index.html").is_file():
        return rev.name
    try:
        src_fd = open_dir(work, (*rev.parts, *relative))
    except OSError as exc:
        raise Invalid("a pasta configurada não existe ou contém uma ligação simbólica") from exc
    try:
        with tempfile.TemporaryDirectory(prefix=".build-", dir=web) as tmp:
            stage = Path(tmp) / "site"
            stage.mkdir(mode=0o755)
            copy_public(src_fd, stage)
            index = stage / "index.html"
            if not index.is_file() or not index.stat().st_size:
                raise Invalid("index.html ausente ou vazio")
            if revision(work) != rev:
                raise Invalid("a revisão mudou durante a publicação")
            final = web / name
            if final.exists():
                shutil.rmtree(final)
            stage.rename(final)
            link = Path(tmp) / "link"
            link.symlink_to(name)
            os.replace(link, active)
    finally:
        os.close(src_fd)
    print(f"Publicado {rev.name}", flush=True)
    prune(web, name, keep)
    return rev.name


def prune(web, name, keep):
    # A publicação ativa fica sempre fora da contagem.
    old = sorted((p for p in web.glob("r-*") if p.name != name and SHA.fullmatch(p.name[2:])),
                 key=lambda p: p.stat().st_mtime, reverse=True)
    for p in old[keep:]:
        shutil.rmtree(p, ignore_errors=True)


def run():
    os.umask(0o022)
    work, web = Path("/git/work"), Path("/web")
    folder = os.environ["PUBLISH_DIR"]
    components(folder)
    keep = int(os.environ.get("KEEP_PREVIOUS", "1"))
    if not 1 <= keep <= 30:
        raise Invalid("Retenção inválida.")
    if (web / "current").is_symlink():
        prune(web, os.readlink(web / "current"), keep)
    previous = ""
    for folder_tmp in web.glob(".build-*"):
        shutil.rmtree(folder_tmp, ignore_errors=True)
    while True:
        try:
            if not (work / "current").is_symlink():
                message = "À espera da primeira sincronização."
            else:
                message = "OK " + publish(work, web, folder, keep)
        except (Invalid, OSError, RecursionError) as exc:
            detail = str(exc) if isinstance(exc, Invalid) else type(exc).__name__
            message = "Revisão recusada. " + detail
        if message != previous:
            print(message, flush=True)
            tmp = web / ".status.tmp"
            tmp.write_text(message + "\n", encoding="utf-8")
            tmp.replace(web / ".status")
            if message.startswith("Revisão recusada"):
                tmp.write_text(message + "\n", encoding="utf-8")
                tmp.replace(web / ".last-error")
            previous = message
        time.sleep(2 if message.startswith("OK ") else 5)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    run()
