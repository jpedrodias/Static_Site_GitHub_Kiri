"""Leitura do estado instalado. Nunca devolver linhas de erro brutas do Git."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess as sp
import time
from zoneinfo import ZoneInfo

import images
from project import ROOT, STATE, Problem
from publish import Invalid, SHA
import routes
import schedule


def select(p, key=None, *, git_only=False):
    entries = p.sites if git_only else p.routes
    if key is not None:
        if git_only and key in p.proxies:
            raise Problem("Este comando só se aplica a origens Git.")
        if key not in entries:
            raise Problem("Identificador de rota desconhecido.")
        return [entries[key]]
    return list(entries.values())


def revision(link, prefix=""):
    try:
        value = Path(os.readlink(link)).name
        if value.startswith(prefix) and SHA.fullmatch(value[len(prefix):]):
            return value[len(prefix):]
    except OSError:
        pass
    return None


def message(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as file:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                return file.read(256).decode("utf-8", "replace").strip()
    except OSError:
        pass
    return ""


def row(site, code, running):
    if isinstance(site, routes.Proxy):
        if not site.enabled:
            state = "desativada"
        elif "web" not in running:
            state = "parada"
        elif not code or code >= 500:
            state = "indisponível"
        elif 200 <= code < 400 or code in (401, 403):
            state = "ativa"
        else:
            state = "degradada"
        return dict(type="proxy", id=site.key, path=site.path, enabled=site.enabled,
                    upstream=site.upstream, strip_prefix=site.strip_prefix, state=state, http=code)
    tz = ZoneInfo(site.env["TZ"])

    def date(ns):
        return datetime.fromtimestamp(ns / 1e9, tz).isoformat(timespec="seconds") if ns else None

    received = revision(site.git / "work/current")
    published = revision(site.web / "current", "r-")
    success = images.last_ok(site)
    sync_error = site.git / "sync-error"
    pub_error = site.web / ".last-error"
    error = max((sync_error, pub_error), key=images.stamp)
    last_error = message(error)
    status = message(site.web / ".status")
    seconds = int(site.interval[:-1]) * {"s": 1, "m": 60, "h": 3600}[site.interval[-1]]
    stale = not success or datetime.now().timestamp() - success / 1e9 > seconds * 2 + 300
    failed = images.stamp(sync_error) > success or status.startswith("Revisão recusada")
    expected = {"web", "sync" + site.suffix, "publish" + site.suffix}
    if not site.enabled:
        state = "desativada"
    elif not expected <= running:
        state = "parada"
    elif code == 503 and not published:
        state = "pendente"
    elif code != 200:
        state = "indisponível"
    elif failed or stale or received != published or not published or not status.startswith("OK "):
        state = "degradada"
    else:
        state = "ativa"
    return dict(type="git", id=site.key, path=site.path, git_repo=site.repo, git_branch=site.env["GIT_BRANCH"],
                publish_dir=site.env["PUBLISH_DIR"], sync_interval=site.interval,
                spa_mode=site.spa, enabled=site.enabled, keep_previous=site.keep, state=state,
                last_sync=date(success), received=received, published=published, http=code,
                publisher=status, last_error=last_error or None, last_error_at=date(images.stamp(error)),
                sync_stale=stale, sync_failed=images.stamp(sync_error) > success)


def table(headers, rows):
    data = [headers] + [[str(v) if v is not None else "—" for v in values] for values in rows]
    widths = [max(len(v) for v in column) for column in zip(*data)]
    for values in data:
        print("  ".join(v.ljust(w) for v, w in zip(values, widths)).rstrip())


def inspect_route(p, site, running):
    start = time.monotonic()
    code = images.http_status(p, site.path, check_body=not isinstance(site, routes.Proxy))
    elapsed = round((time.monotonic() - start) * 1000)
    result = row(site, code, running)
    if isinstance(site, routes.Proxy):
        result["response_ms"] = elapsed if code else None
    return result


def display(p, key=None, *, as_json=False, compact=False):
    sites = select(p, key)
    data = images.get_state(p)["current"]
    running = images.running(p)
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(lambda s: inspect_route(p, s, running), sites))
    if as_json:
        print(json.dumps(dict(project=p.unit, engine=p.engine, images=data,
                              running=sorted(running), scheduler=schedule.installed(),
                              routes=rows), ensure_ascii=False, indent=2))
        return
    if not compact:
        print(f"Projeto {p.unit} | {p.engine} | {p.env['BIND_IP']}:{p.env['HTTP_PORT']}")
        for role, im in data.items():
            print(f"  {role} {im['tag']} ({im['id'][:12]})")
        services = ["web"] if key else []
        if key and key in p.sites:
            services += ["sync"+sites[0].suffix, "publish"+sites[0].suffix]
        if not key or sites[0].enabled:
            p.compose(data, "ps", "-a", *services, check=False)
    table(["ID", "Rota", "Tipo", "Origem", "Branch", "Estado", "Intervalo", "Última sincronização",
           "Publicado", "HTTP"],
          [[r["id"], r["path"], r["type"], r.get("git_repo") or r.get("upstream"), r.get("git_branch"),
            r["state"], r.get("sync_interval"), r.get("last_sync"), (r.get("published") or "—")[:12],
            r["http"]] for r in rows])
    if not compact:
        for site, r in zip(sites, rows):
            if isinstance(site, routes.Proxy):
                timing = f'{r["response_ms"]} ms' if r["response_ms"] is not None else "sem resposta"
                print(site.key, "|", "remover prefixo" if site.strip_prefix else "manter prefixo",
                      "| HTTP", timing)
                continue
            print(site.key, "| pasta", r["publish_dir"], "| dados", site.data, "| publicação", site.web)
            print("  Recebida", r["received"] or "—", "| publicada", r["published"] or "—")
            print("  Publicador", r["publisher"] or "—")
            if r["last_error"]:
                print("  Último erro", r["last_error_at"], r["last_error"])
        schedule.report(p)


def usage(path):
    total = 0
    if not path.exists() or path.is_symlink():
        return total
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            try:
                total += (Path(root)/name).lstat().st_blocks * 512
            except FileNotFoundError:
                continue
    return total


def storage(p, key=None):
    rows = []
    for site in select(p, key, git_only=True):
        git, web = usage(site.git), usage(site.web)
        rows.append([site.key, git, web, git+web, site.keep])
    table(["ID", "Git (bytes)", "Web (bytes)", "Total (bytes)", "Retenção anterior"], rows)
    print("Espaço livre em repo/ (bytes)", shutil.disk_usage(ROOT/"repo").free)


def doctor(p, key=None):
    problems = []

    def check(title, operation):
        try:
            if operation() is False:
                raise Problem("verificação falhou")
        except (Problem, Invalid, OSError, sp.SubprocessError, ValueError, KeyError) as exc:
            detail = str(exc) if isinstance(exc, (Problem, Invalid)) else type(exc).__name__
            print("ERRO", title, "—", detail)
            problems.append(title)
            return False
        print("OK", title)
        return True

    check("configuração local", lambda: routes.desired(p))
    check("operação concluída", lambda: not any((STATE/name).exists()
          for name in ("transaction.json", "upgrade-pending.json")))
    if p is None:
        raise Problem("Serviço sem instalação. Verifique a configuração e execute setup.")
    sites = select(p, key)
    check("proprietário e permissões", lambda: all(
        not path.is_symlink() and path.stat().st_uid == os.geteuid() and not path.stat().st_mode & 0o002
        for path in (ROOT, STATE, ROOT/".env", ROOT/"config")))
    check("espaço disponível", lambda: shutil.disk_usage(ROOT/"repo").free > 0)
    check("motor e Compose", p.engine_check)
    check("configuração Compose", lambda: p.compose(None, "config", "--quiet"))
    live = set()
    check("estado dos contentores", lambda: live.update(images.running(p)))
    args = [] if p.legacy else ["-c", "/etc/site-nginx/nginx.conf"]
    check("Nginx", lambda: p.compose(None, "exec", "-T", "web", "nginx", "-t", "-q", *args))
    if p.env["AUTO_UPDATE"] == "true":
        check("agendamento", lambda: schedule.healthy(p))
    for site in sites:
        if not site.enabled:
            continue
        if isinstance(site, routes.Proxy):
            check(site.key+" contentor web", lambda: "web" in live)
            status = inspect_route(p, site, live)
            check(f'{site.key} proxy HTTP {status["http"] or "sem resposta"}',
                  lambda: status["state"] == "ativa")
            continue
        def services():
            return {"web", "sync"+site.suffix, "publish"+site.suffix} <= live
        check(site.key+" contentores", services)
        check(site.key+" acesso Git", lambda: site.test_auth(quiet=True))
        check(site.key+" escrita nos dados", lambda: all(not d.is_symlink() and os.access(d, os.W_OK)
                                                       for d in (site.git, site.web)))
        status = row(site, images.http_status(p, site.path), live)
        check(site.key+" sincronização", lambda: not status["sync_failed"] and not status["sync_stale"])
        check(site.key+" publicação", lambda: bool(status["published"]) and
              status["received"] == status["published"] and status["publisher"].startswith("OK "))
        check(site.key+" HTTP", lambda: status["http"] == 200)
    if problems:
        raise Problem(f"{len(problems)} verificações falharam.")
