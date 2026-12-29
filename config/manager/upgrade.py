"""Atualização transacional do gestor, independente de imagens e conteúdos."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess as sp
import sys
import time

import deployment
import images
from project import BASE_ENV, ROOT, STATE, Problem, atomic, save
from releases import FILES, arguments, fetch
import routes

PENDING = STATE / "upgrade-pending.json"
PREVIOUS = STATE / "upgrade-previous.json"
GENERATED = {"compose.yml", ".state/settings.json", ".state/nginx/nginx.conf",
             ".state/previous.json", ".state/transaction.json"}


def safe_path(name):
    """Verificar cada componente antes de ler ou substituir um ficheiro da instalação."""
    path = ROOT
    for part in Path(name).parts:
        path /= part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        required = stat.S_ISREG if path == ROOT/name else stat.S_ISDIR
        if (not required(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022
                or (path == ROOT/name and stat.S_IMODE(info.st_mode) & ~0o755)):
            raise Problem(f"Verifique o tipo, proprietário e permissões de {path}.")
    return path


def require_installation():
    for name in (".state/settings.json", ".state/images.json", ".state/lock", "compose.yml",
                 ".state/upgrade-pending.json", ".state/upgrade-previous.json"):
        safe_path(name)
    if not all(path.is_file() for path in (routes.SAVED, STATE/"images.json", ROOT/"compose.yml")):
        raise Problem("Execute estes comandos na pasta de uma instalação existente.")


def current():
    p = routes.installed()
    if not p:
        raise Problem("Falta a configuração instalada.")
    desired = routes.desired(p)
    deployment.check_identity(desired, p)
    if routes.snapshot(p) != routes.snapshot(desired):
        raise Problem("Há alterações pendentes. Reveja o .env e routes.json antes de atualizar.")
    return p


def files_for(p):
    generated = {f".state/sources/{site.sid}/{name}" for site in p.enabled_sites
                 for name in ("passwd", "sparse-checkout")}
    return GENERATED | FILES | generated


def read_files(names):
    result = {}
    for name in sorted(names):
        path = safe_path(name)
        if path.exists():
            result[name] = [path.read_bytes().decode("utf-8"), stat.S_IMODE(path.stat().st_mode)]
        else:
            result[name] = None
    return result


def write_files(files):
    for name, value in files.items():
        path = safe_path(name)
        if value is None:
            path.unlink(missing_ok=True)
        else:
            text, mode = value
            if path.exists() and path.read_bytes() == text.encode() and stat.S_IMODE(path.stat().st_mode) == mode:
                continue
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            atomic(path, text, mode & 0o755)


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def check(options):
    if PENDING.exists() or deployment.JOURNAL.exists():
        raise Problem("Operação interrompida. Execute um comando com bloqueio antes de comparar.")
    p = current()
    package = fetch(options)
    old = read_files(FILES)
    local = {name: entry[0] if entry else None for name, entry in old.items()}
    print("Aplicação instalada", fingerprint(local)[:16], "| candidata", fingerprint(package)[:16])
    changes = {}
    for name, text in package.items():
        executable = old[name] is not None and old[name][1] & 0o100
        if local[name] != text or (name.endswith(".sh") and not executable):
            print("Alterar" if old[name] else "Criar", name)
            changes[name] = [text, 0o755 if name.endswith(".sh") else 0o644]
    if p.legacy:
        print("Migrar a configuração da instalação de origem única.")
    if not changes and not p.legacy:
        print("A aplicação já corresponde à origem indicada.")
    return p, changes


def capture(p):
    return {"files": read_files(files_for(p)), "root": str(ROOT)}


def read_backup(path):
    if not safe_path(str(path.relative_to(ROOT))).is_file():
        raise Problem("Não há uma cópia anterior da aplicação nesta instalação.")
    try:
        data = json.loads(path.read_text())
        files = data["files"]
        settings = json.loads(files[".state/settings.json"][0])
        p = routes.from_snapshot(settings)
        if (data["root"] != str(ROOT) or set(files) != files_for(p)
                or files[".state/transaction.json"] is not None or not files["compose.yml"]):
            raise ValueError
        for value in files.values():
            if value is not None:
                text, mode = value
                if not isinstance(text, str) or type(mode) is not int or mode & ~0o755:
                    raise ValueError
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise Problem("Cópia inválida ou de outra instalação.") from exc
    return p, data


def verify(p, changed=(), since=0):
    required = {site.key for site in p.enabled_sites}
    deployment.verify(p, required, p.services, None)
    if not images.ready(p, images.get_state(p)["current"], changed, since, seconds=60):
        raise Problem("Falha na verificação dos serviços e dos índices publicados.")
    if "publish" in changed and any(not (s.web/".status").read_text().startswith("OK ")
                                    for s in p.enabled_sites):
        raise Problem("O novo publicador não confirmou todas as publicações.")
    print("Serviços e rotas verificados", ", ".join(sorted(required | p.proxies.keys())))


def restore(p, data):
    write_files(data["files"])
    # Restaurar também os bind mounts de ficheiros trocados atomicamente.
    p.compose(None, *deployment.UP, "--force-recreate")
    verify(p)


def recover():
    if PENDING.exists():
        print("A recuperar a versão anterior da aplicação.", flush=True)
        compensate()
        raise Problem("Aplicação recuperada. Reveja o estado e repita o pedido.")


def compensate():
    try:
        p, data = read_backup(PENDING)
        restore(p, data)
    except Exception as exc:
        raise Problem("Recuperação incompleta. Conserve .state/upgrade-pending.json e use "
                      "o gestor do pacote de confiança para retomar.") from exc
    PENDING.unlink()
    print("Aplicação e serviços anteriores repostos.")


def activate():
    """Chamado num intérprete novo, com o bloqueio herdado do gestor."""
    try:
        old = current()
        new = routes.desired(old)
        deployment.plan(new, old)
        deployment.install(new, old)
    except (Problem, OSError, sp.SubprocessError, ValueError, KeyError) as exc:
        sys.exit(f"Erro ao aplicar a versão candidata: {exc}")


def install(options, fd):
    p, changes = check(options)
    if not changes and not p.legacy:
        return
    p.engine_check()
    if not p.services <= images.running(p):
        raise Problem("Inicie os serviços antes de atualizar a aplicação.")
    if any(code != 200 for code in images.probes(p, compare=True).values()):
        raise Problem("Há rotas sem publicação válida. Verifique o serviço antes de atualizar.")
    before = capture(p)
    save(PENDING, before)
    try:
        write_files(changes)
        # O pai mantém o código anterior em memória e pode repô-lo mesmo se o
        # candidato não arrancar. O filho herda o mesmo flock até ao fim do apply.
        print("A aplicar a atualização da aplicação.", flush=True)
        help_text = sp.check_output([ROOT/"manage.sh", "help"], cwd=ROOT, env=BASE_ENV,
                                    timeout=20, text=True)
        if not all(name in help_text for name in ("check-upgrade", "rollback-upgrade")):
            raise Problem("O gestor candidato não suporta a atualização e a reversão.")
        changed = set()
        if "config/manager/publish.py" in changes:
            changed.add("publish")
        if "config/git-sync/observe.sh" in changes:
            changed.add("sync")
        started = time.time_ns()
        child = sp.run([sys.executable, "-IB", "-c",
                        "import sys; sys.path.insert(0, 'config/manager'); import upgrade; upgrade.activate()"],
                       cwd=ROOT, env=BASE_ENV, stdin=sp.DEVNULL, pass_fds=(fd,))
        if child.returncode:
            raise Problem("A versão candidata falhou durante a aplicação.")
        new = current()
        if routes.snapshot(p) != routes.snapshot(new) or new.legacy:
            raise Problem("O candidato alterou a configuração da instalação.")
        verify(new, changed, started)
        before["after"] = fingerprint(capture(new))
        save(PENDING, before)
        PENDING.replace(PREVIOUS)
    except (Exception, KeyboardInterrupt):
        if PENDING.exists():
            compensate()
        raise
    print("Aplicação atualizada. Cópia anterior em", PREVIOUS)


def rollback():
    old, data = read_backup(PREVIOUS)
    p = current()
    before = capture(p)
    if data.get("after") != fingerprint(before):
        raise Problem("A aplicação ou a configuração mudou após a atualização. "
                      "A reposição automática iria substituir alterações posteriores.")
    p.engine_check()
    save(PENDING, before)
    try:
        restore(old, data)
        PREVIOUS.unlink()
        PENDING.unlink()
    except (Exception, KeyboardInterrupt):
        if PENDING.exists():
            compensate()
        raise
    print("Reposta a versão anterior da aplicação.")
