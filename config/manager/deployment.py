"""Aplicação por fases. O gestor detém o bloqueio desde a leitura até à confirmação."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import tempfile
import time

import images
import render
import routes
import schedule
from project import ROOT, STATE, Problem, atomic, save

JOURNAL = STATE / "transaction.json"
SAVED_FILES = (render.COMPOSE, render.NGINX, routes.SAVED)
UP = ("up", "-d", "--pull", "never", "--no-build")


def check_identity(p, old):
    if old and (old.unit != p.unit or old.engine != p.engine):
        raise Problem("Execute uninstall antes de mudar PROJECT_NAME ou ENGINE.")
    if render.COMPOSE.is_symlink() or (render.COMPOSE.exists() and
            not render.COMPOSE.read_text().startswith("# Gerido por ./manage.sh")):
        raise Problem("Existe um compose.yml externo. Use uma pasta nova para o projeto.")


def changes(p, old):
    """Um par por origem. O caminho HTTP e o modo SPA só afetam o Nginx."""
    check_identity(p, old)
    services = old.services if old else set()
    added, removed = p.services - services, services - p.services
    modified = set()
    if old:
        if old.legacy:
            modified.update(services & p.services)
        if any(old.env[k] != p.env[k] for k in ("BIND_IP", "HTTP_PORT")) or old.sid != p.sid:
            modified.add("web")
        for site in p.enabled_sites:
            prev = old.sites.get(site.key)
            if prev and prev.enabled:
                if prev.sid != site.sid or prev.interval != site.interval:
                    modified.add("sync" + site.suffix)
                if prev.sid != site.sid or prev.keep != site.keep:
                    modified.add("publish" + site.suffix)
    reload = not render.NGINX.exists() or render.NGINX.read_text() != render.nginx_text(p)
    return added, modified, removed, reload


def plan(p, old):
    added, modified, removed, reload = changes(p, old)
    print("Projeto", p.unit, "|", p.engine)
    if old and old.legacy:
        print("Migrar a instalação de origem única, preservando dados e chaves.")
    previous = old.routes if old else {}
    for site in sorted(p.routes.values(), key=lambda s: s.path):
        prev = previous.get(site.key)
        state = "ativa" if site.enabled else "desativada"
        if isinstance(site, routes.Proxy):
            print(site.key, site.path, "proxy", site.upstream,
                  "remover prefixo" if site.strip_prefix else "manter prefixo", state)
        else:
            print(site.key, site.path, site.repo, site.env["GIT_BRANCH"], site.env["PUBLISH_DIR"],
                  site.interval, "SPA" if site.spa else "estático", "anteriores", site.keep, state)
        if prev and prev.path != site.path:
            print("  Libertar", prev.path)
    if old:
        for key in sorted(previous.keys() - p.routes.keys()):
            print("Remover rota", key, previous[key].path, "e libertar o caminho.")
        for key in sorted(p.env):
            if p.env[key] != old.env[key] and key != "ENGINE":
                print("Alterar", key, old.env[key], "→", p.env[key])
    for title, items in (("Criar", added), ("Alterar", modified), ("Retirar", removed)):
        if items:
            print(title, ", ".join(sorted(items)))
    if reload and "web" not in added | modified:
        print("Recarregar Nginx.")
    if not (added or modified or removed or reload) and old and routes.snapshot(old) == routes.snapshot(p):
        print("Sem alterações de configuração.")


@contextmanager
def candidate(p, content):
    with tempfile.TemporaryDirectory(dir=STATE) as folder_name:
        file = Path(folder_name) / "compose.yml"
        atomic(file, content)
        p.compose(None, "config", "--quiet", file=file)
        yield file


def test_nginx(p, image, config):
    # A pasta montada contém apenas a configuração a verificar.
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        path = Path(tmp) / "nginx.conf"
        atomic(path, config, 0o644)
        p.cli("run", "--rm", "--network", "none", "--read-only", "--cap-drop=ALL",
              "--security-opt", "no-new-privileges=true", "--user", "101:101",
              "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777",
              "--entrypoint", "nginx", "-v", f"{path}:/etc/nginx/nginx.conf:ro",
              image, "-t", "-q", timeout=45)


def install_images(p, target):
    # Conservar as opções instaladas, incluindo o formato anterior à migração.
    text = render.COMPOSE.read_text()
    active = images.get_state(p)
    for role, image in target.items():
        for group in (active.get("previous", {}), active["current"]):
            if role in group:
                text = text.replace('image: "' + group[role]["ref"] + '"', 'image: "' + image["ref"] + '"')
    # A reposição também cobre uma atualização interrompida antes de guardar images.json.
    for role, image in target.items():
        pattern = r'image: "' + re.escape(p.unit + "-" + role) + r':[a-f0-9]{20}"'
        text = re.sub(pattern, 'image: "' + image["ref"] + '"', text)
    with candidate(p, text) as file:
        conf = ROOT/"config/nginx/nginx.conf" if p.legacy else render.NGINX
        test_nginx(p, target["web"]["ref"], conf.read_text())
        atomic(render.COMPOSE, text)
        p.compose(None, *UP, file=file)


def capture(p, old, content, editing):
    files = list(SAVED_FILES) + ([routes.FILE] if editing else [])
    txn = {"new": routes.snapshot(p), "compose": content,
           "running": sorted(images.running(old)) if old else [],
           "files": {str(f.relative_to(ROOT)): f.read_text() if f.exists() else None for f in files}}
    save(JOURNAL, txn)
    return txn


def reload_nginx(p, file=None):
    p.compose(None, "exec", "-T", "web", "nginx", "-c", "/etc/site-nginx/nginx.conf", "-s", "reload", file=file)


def recover():
    if not JOURNAL.exists():
        return
    print("A repor a configuração anterior.")
    txn = json.loads(JOURNAL.read_text())
    for path in (*SAVED_FILES, routes.FILE):
        key = str(path.relative_to(ROOT))
        if key in txn["files"]:
            value = txn["files"][key]
            if value is None:
                path.unlink(missing_ok=True)
            else:
                atomic(path, value, 0o644 if path == render.NGINX else 0o600)
    old = routes.installed()
    new = routes.from_snapshot(txn["new"])
    extra = new.services - (old.services if old else set())
    with candidate(new, txn["compose"]) as file:
        if not old:
            new.compose(None, "down", file=file)
        elif extra:
            new.compose(None, "rm", "-s", "-f", *sorted(extra), file=file)
    if old:
        if txn["running"]:
            old.compose(None, *UP, "--no-deps", *txn["running"])
            if not old.legacy and "web" in txn["running"]:
                reload_nginx(old)
        else:
            old.compose(None, "stop")
    JOURNAL.unlink()


def wait_replacements(sites, since, seconds=60):
    deadline = time.monotonic() + seconds
    while sites:
        pending = []
        for site in sites:
            try:
                current = Path(os.readlink(site.git / "work/current")).name
                if (images.last_ok(site) >= since
                        and os.readlink(site.web / "current") == "r-" + current
                        and (site.web / "current/index.html").stat().st_size):
                    continue
            except OSError:
                pass
            pending.append(site)
        if not pending:
            return
        if time.monotonic() >= deadline:
            raise Problem("Sem publicação válida para substituir " + ", ".join(s.key for s in pending))
        sites = pending
        time.sleep(1)


def verify(p, required, services, file, seconds=60):
    deadline = time.monotonic() + seconds
    while True:
        codes = images.probes(p, compare=True)
        if (all(codes.get(key) == 200 for key in required)
                and all(code in (200, 503) for code in codes.values())
                and all(images.http_status(p, s.path) == 404 for s in p.sites.values() if not s.enabled)
                and images.proxies_ready(p)
                and services <= images.running(p, file)):
            return codes
        if time.monotonic() >= deadline:
            raise Problem("Falha na verificação dos serviços ou das rotas.")
        time.sleep(1)


def install(p, old, *, setup=False, editing=False):
    added, modified, removed, reload = changes(p, old)
    p.engine_check()
    render.prepare(p)
    previous = images.probes(old) if old else {}
    healthy_paths = {old.sites[k].path for k, code in previous.items() if code == 200}
    if old:
        # Também preparar o novo índice antes de trocar um proxy ativo por Git.
        healthy_paths.update(route.path for route in old.proxies.values() if route.enabled)
    replacements = []
    for site in p.enabled_sites:
        prev = old.sites.get(site.key) if old else None
        changed = not prev or not prev.enabled or prev.sid != site.sid
        if changed or (setup and site.key == "main"):
            print("A verificar", site.key)
            site.authorize()
        if changed and (site.path in healthy_paths or previous.get(site.key) == 200):
            replacements.append(site)
    current = images.get_state(p, initial=True)["current"]
    text, nginx = p.compose_text(current), render.nginx_text(p)
    if old and render.COMPOSE.read_text() != text and not (added or modified or removed):
        # Alterações ao modelo ou ao UID. O Compose compara cada serviço.
        modified = p.services
    with candidate(p, text) as file:
        test_nginx(p, current["web"]["ref"], nginx)
        txn = capture(p, old, text, editing)
        try:
            needed = added | modified
            if setup or not txn["running"]:
                needed = p.services
            pairs = needed - {"web"}
            started = time.time_ns()
            if pairs:
                p.compose(None, *UP, "--no-deps", *sorted(pairs), file=file)
            wait_replacements(replacements, started)
            if reload:
                atomic(render.NGINX, nginx, 0o644)
            if "web" in needed or "web" not in txn["running"]:
                p.compose(None, *UP, "--no-deps", "web", file=file)
            if reload and "web" in txn["running"] and not old.legacy:
                reload_nginx(p, file)
            required = {s.key for s in p.enabled_sites if previous.get(s.key) == 200
                        or s.path in healthy_paths}
            codes = verify(p, required, needed | {"web"}, file)
            if removed:
                old.compose(None, "rm", "-s", "-f", *sorted(removed))
            if editing:
                save(routes.FILE, p.document)
            if not old or render.COMPOSE.read_text() != text:
                atomic(render.COMPOSE, text)
            if old:
                save(STATE / "previous.json", txn["files"])
            save(routes.SAVED, routes.snapshot(p))
            JOURNAL.unlink()
        except (Exception, KeyboardInterrupt):
            recover()
            raise
    if setup or not old or any(p.env[k] != old.env[k] for k in ("AUTO_UPDATE", "UPDATE_TIME", "TZ")):
        schedule.setup(p)
    schedule.report(p)
    if not old or setup:
        if not images.ready(p, current, seconds=60):
            raise Problem("Serviço instalado. Há rotas pendentes. As tentativas continuam. Consulte status e logs.")
    else:
        for key, code in codes.items():
            if code != 200:
                print("Pendente", key, "HTTP", code)
    print("Configuração aplicada.")
