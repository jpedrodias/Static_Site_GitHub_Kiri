"""Comandos da conta que gere a instalação."""
import argparse
import contextlib
import fcntl
import os
from pathlib import Path
import re
import subprocess as sp
import sys

manager_dir = Path(__file__).absolute().parent
if manager_dir.is_symlink() or any(path.is_symlink() for path in manager_dir.glob("*.py")):
    sys.exit("Erro: verifique as ligações simbólicas e as permissões dos módulos do gestor.")
sys.path.insert(0, str(manager_dir))
import project

UPGRADES = ("check-upgrade", "upgrade", "rollback-upgrade")
# Também permite executar o gestor de um pacote novo na pasta de uma instalação antiga.
if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] in UPGRADES:
    project.set_root(Path.cwd())

import deployment
import diagnostics
import images
import routes
import schedule
from project import ROOT, STATE, Problem, folder
from publish import Invalid

HELP = """./manage.sh COMANDO [ID]
  help                     Mostrar esta ajuda
  validate / plan          Validar ou prever alterações, sem as aplicar
  setup / apply            Instalar ou aplicar as alterações necessárias
  routes                   Listar as rotas instaladas
  add ID                   Adicionar uma rota Git ou proxy (opções em add --help)
  remove ID                Remover e libertar a rota, conservando dados e chaves
  enable ID / disable ID   Ativar ou desativar uma rota adicional
  generate-key [ID]        Gerar uma chave SSH ou reutilizar a existente
  public-key [ID]          Mostrar a chave pública
  test-auth [ID]           Verificar o acesso de leitura à branch
  rotate-key [ID]          Preparar e testar outra chave antes de a ativar
  start / stop / restart   Iniciar, parar ou reiniciar a instalação
  status [ID] [--json]     Consultar serviços, revisões, HTTP e agendamento
  doctor [ID]              Diagnosticar a instalação, o Git e os proxies
  storage [ID]             Consultar a ocupação do disco das origens Git
  check-nginx              Mostrar a versão do Nginx
  logs [ID]                Seguir os registos (proxy usa o Nginx partilhado)
  sync [ID] / sync-all     Pedir a sincronização de uma ou de todas as origens Git
  check-updates            Descarregar e comparar imagens
  update / rollback        Atualizar ou repor imagens da instalação
  check-upgrade            Comparar a aplicação com o GitHub ou um ZIP, sem aplicar
  upgrade                  Atualizar a aplicação e verificar as rotas (ver upgrade --help)
  rollback-upgrade         Repor a aplicação anterior a partir da cópia local
  uninstall                Retirar agendamento e contentores, conservando dados e chaves
Sem ID, sync e os comandos SSH usam main. Os restantes comandos de consulta abrangem a instalação.
"""


@contextlib.contextmanager
def lock():
    with (STATE/"lock").open("a") as f:
        try:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise Problem("Já existe uma operação de gestão em curso.") from None
        yield f.fileno()


def add_values(args):
    parser = argparse.ArgumentParser(prog="./manage.sh add", add_help=False, allow_abbrev=False,
                                     description="Adicionar uma rota Git ou um proxy HTTP para a rede local.")
    parser.add_argument("-h", "--help", action="help", help="Mostrar opções.")
    parser.add_argument("id")
    parser.add_argument("--type", choices=["git", "proxy"], help="Tipo de rota (por omissão, git).")
    parser.add_argument("--upstream", help="Destino do proxy, por exemplo http://192.168.1.20:5000.")
    parser.add_argument("--strip-prefix", choices=["true", "false"],
                        help="Remover o prefixo ao encaminhar (por omissão, true).")
    for option in ("path", "git-repo", "git-branch", "publish-dir", "sync-interval"):
        parser.add_argument("--"+option)
    parser.add_argument("--spa-mode", choices=["true", "false"])
    parser.add_argument("--keep-previous", type=int)
    parser.add_argument("--disabled", action="store_true")
    values = vars(parser.parse_args(args))
    key = values.pop("id")
    if values.pop("disabled"):
        values["enabled"] = False
    interactive = sys.stdin.isatty() and len(args) == 1
    if interactive:
        kind = input("Tipo de rota [1 Git / 2 proxy] (1) > ").strip().lower()
        if kind in ("2", "proxy"):
            values["type"] = "proxy"
        elif kind not in ("", "1", "git"):
            raise Problem("Escolha Git ou proxy.")
    proxy = values["type"] == "proxy"
    if proxy and any(values[k] is not None for k in
                     ("git_repo", "git_branch", "publish_dir", "sync_interval", "spa_mode", "keep_previous")):
        raise Problem("As opções Git não se aplicam a um proxy.")
    if not proxy and (values["upstream"] is not None or values["strip_prefix"] is not None):
        raise Problem("Use --type proxy para configurar um serviço HTTP.")
    fields = [("path", "Rota HTTP")]
    if proxy:
        fields.append(("upstream", "Endereço do serviço"))
    else:
        fields.extend([("git_repo", "Endereço GitHub"), ("git_branch", "Branch"),
                       ("publish_dir", "Pasta pública")])
    for field, prompt in fields:
        if values[field] is None:
            if not sys.stdin.isatty():
                raise Problem("Faltam opções. Consulte ./manage.sh add --help.")
            values[field] = input(prompt + " > ").strip()
    for field in ("spa_mode", "strip_prefix"):
        if values[field] is not None:
            values[field] = values[field] == "true"
    if proxy and interactive:
        for field, prompt in (("strip_prefix", "Remover prefixo da rota"), ("enabled", "Ativar imediatamente")):
            answer = input(prompt + " [S/n] > ").strip().lower()
            if answer not in ("", "s", "sim", "n", "não", "nao"):
                raise Problem("Responda sim ou não.")
            values[field] = answer in ("", "s", "sim")
    return key, {k: v for k, v in values.items() if v is not None}


def permissions():
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(ROOT)):
        raise Problem("Use um caminho sem espaços, por exemplo ~/Static_Site_GitHub_Kiri.")
    for path in (ROOT, ROOT/"manage.sh", ROOT/".env", ROOT/"config",
                 ROOT/"config/manager", ROOT/"config/nginx", ROOT/"config/git-sync"):
        st = path.lstat()
        if path.is_symlink() or st.st_uid != os.geteuid() or st.st_mode & 0o002:
            raise Problem(f"Verifique o proprietário e as permissões de {path}.")


def sync(p, sites):
    live = images.running(p)
    failed = []
    for site in sites:
        service = "sync" + site.suffix
        if not site.enabled or service not in live:
            failed.append(site.key)
            continue
        if p.compose(None, "kill", "-s", "SIGHUP", service, check=False):
            if p.compose(None, "restart", service, check=False):
                failed.append(site.key)
                continue
        print("Sincronização pedida para", site.key)
    if failed:
        raise Problem("Sincronização não iniciada em " + ", ".join(failed))


def main(action, args):
    if action in ("help", "-h", "--help"):
        print(HELP)
        return
    if action in UPGRADES:
        import upgrade
        options = upgrade.arguments(action, args)
        permissions()
        upgrade.require_installation()
        if action == "check-upgrade":
            return upgrade.check(options)
        with lock() as fd:
            upgrade.recover()
            deployment.recover()
            if action == "rollback-upgrade":
                return upgrade.rollback()
            return upgrade.install(options, fd)
    as_json = action == "status" and "--json" in args
    if as_json:
        args.remove("--json")
    edit = action in ("enable", "disable", "remove", "add")
    auth = action in ("generate-key", "public-key", "test-auth", "rotate-key")
    values = None
    if action == "add":
        key, values = add_values(args)
    else:
        if len(args) > 1 or (args and not (edit or auth or action in
                                         ("sync", "status", "logs", "storage", "doctor"))):
            raise Problem("Argumentos inválidos. Consulte ./manage.sh help.")
        key = args[0] if args else None
    if edit and not key:
        raise Problem("Indique o identificador da rota.")
    if action in ("validate", "plan"):
        old = routes.installed()
        p = routes.desired(old)
        if action == "plan":
            return deployment.plan(p, old)
        print("Configuração válida.", p.name, "| origens ativas", len(p.enabled_sites),
              "| proxies ativos", sum(route.enabled for route in p.proxies.values()))
        return
    if action == "doctor":
        return diagnostics.doctor(routes.installed(), key)
    permissions()
    folder(STATE, 0o700)
    if action in ("status", "routes", "storage", "logs", "check-nginx"):
        p = routes.installed()
        if not p:
            raise Problem("Execute ./manage.sh setup para instalar o serviço.")
        if deployment.JOURNAL.exists() or (STATE/"upgrade-pending.json").exists():
            print("Aplicação em curso ou interrompida. Verifique com doctor.", file=sys.stderr)
        if action in ("status", "routes"):
            return diagnostics.display(p, key, as_json=as_json, compact=action == "routes")
        if action == "storage":
            return diagnostics.storage(p, key)
        if action == "check-nginx":
            return p.compose(None, "exec", "-T", "web", "nginx", "-v")
        services = []
        if key:
            site = diagnostics.select(p, key)[0]
            if not site.enabled:
                raise Problem("A rota está desativada.")
            if isinstance(site, routes.Proxy):
                print("Registos do Nginx partilhados por todas as rotas.", flush=True)
                services = ["web"]
            else:
                services = ["sync"+site.suffix, "publish"+site.suffix]
        return p.compose(None, "logs", "-f", "--tail", "100", *services, timeout=None)

    with lock():
        if (STATE/"upgrade-pending.json").exists():
            import upgrade
            upgrade.recover()
        deployment.recover()
        old = routes.installed()
        if action in ("setup", "apply") or edit or auth:
            p = routes.desired(old)
            if auth:
                site = diagnostics.select(p, key or "main", git_only=True)[0]
                if action == "public-key":
                    return site.show_key()
                site.prepare()
                if action == "generate-key":
                    if not site.private:
                        raise Problem("HTTPS público não usa uma Deploy Key.")
                    site.generate("deploy_key")
                    return site.show_key()
                if action == "rotate-key":
                    return site.authorize(True)
                return site.test_auth()
            if edit:
                doc = routes.change(p.document, action, key, values)
                p = routes.desired(old, doc)
                deployment.plan(p, old)
            return deployment.install(p, old, setup=action == "setup", editing=edit)
        if not old:
            raise Problem("Execute ./manage.sh setup para instalar o serviço.")
        p = old
        if action == "uninstall":
            schedule.remove(p)
            p.compose(None, "down")
            routes.SAVED.unlink(missing_ok=True)
            p.store.unlink(missing_ok=True)
            print("Serviço removido. Conservados dados, chaves e imagens locais.")
        elif action in ("start", "restart"):
            p.engine_check()
            p.compose(None, *deployment.UP)
            if action == "restart":
                p.compose(None, "restart")
        elif action == "stop":
            p.compose(None, "stop")
        elif action in ("sync", "sync-all"):
            sync(p, p.enabled_sites if action == "sync-all" else
                 diagnostics.select(p, key or "main", git_only=True))
        elif action in ("_scheduled", "update", "check-updates", "rollback"):
            if action == "_scheduled":
                if p.env["AUTO_UPDATE"] != "true" or not schedule.due(p) or not images.running(p):
                    return
            if action != "check-updates" and not images.running(p):
                raise Problem("Inicie o serviço antes de atualizar ou reverter.")
            p.engine_check()
            images.update(p, action)
        else:
            raise Problem("Comando desconhecido. Execute ./manage.sh help.")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main(sys.argv[1] if len(sys.argv)>1 else "help", sys.argv[2:])
    except KeyboardInterrupt:
        print("\nOperação interrompida.", file=sys.stderr)
        sys.exit(130)
    except (Problem, Invalid, OSError, sp.SubprocessError, ValueError, KeyError, EOFError) as exc:
        print("Erro:", exc, file=sys.stderr)
        sys.exit(1)
