"""Comandos para uma instalação gerida pela conta que executa o motor."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess as sp
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
from project import ROOT, STATE, Project, Problem, read_env, atomic, save, folder, cmd
from publish import Invalid
import schedule
from images import apply, ready, http_ok, get_state, update

HELP="""./manage.sh COMANDO
  validate         Validar os valores do .env sem alterar o sistema
  setup            Autorizar, instalar, aplicar o .env e ativar no arranque
  public-key       Mostrar apenas a chave pública
  test-auth        Verificar acesso à branch com a credencial do site
  rotate-key       Preparar outra chave e ativá-la depois da autorização
  start / stop     Iniciar ou parar o site e a sincronização
  restart          Reiniciar a configuração instalada
  status           Mostrar contentores, revisão, estado HTTP e atualizações
  check-nginx      Mostrar a versão do Nginx no contentor em execução
  logs             Seguir os logs dos três serviços (Ctrl+C para sair)
  sync             Pedir uma sincronização imediata do conteúdo
  check-updates    Descarregar e comparar imagens sem substituir contentores
  update           Procurar e aplicar atualizações das imagens
  rollback         Repor o conjunto anterior de imagens
  uninstall        Retirar agendamento e contentores, mantendo dados e chaves
  help             Mostrar esta ajuda
Depois de alterar o .env, volte a executar ./manage.sh setup.
"""
SAVED=STATE/"settings.json"


def active(p):
    rows = p.compose(get_state(p)["current"],"ps","--status","running","-q",capture=True,timeout=30)
    return bool(rows.strip())


def display(p):
    images=get_state(p)["current"]
    print(f"Projeto {p.unit} | {p.engine} | branch {p.env['GIT_BRANCH']}")
    print(f"Pasta no GitHub {p.env['PUBLISH_DIR']} | dados {p.data}")
    print(f"Porta {p.env['BIND_IP']}:{p.env['HTTP_PORT']}")
    for service,im in images.items():
        print(f"  {service}: {im['tag']} ({im['id'][:12]})")
    p.compose(images,"ps","-a",check=False)
    for label,link in (("Recebida",p.data/"git/work/current"),("Publicada",p.data/"web/current")):
        print(label+": "+(repr(Path(os.readlink(link)).name) if link.is_symlink() else "pendente"))
    info=p.data/"web/.status"
    if info.exists() and stat.S_ISREG(info.lstat().st_mode):
        with info.open("rb") as f:
            print("Publicador:",repr(f.read(256).decode("utf-8","replace").strip()))
    print("HTTP em /:", "OK" if http_ok(p) else "indisponível")
    schedule.report(p)


@contextlib.contextmanager
def lock():
    with (STATE/"lock").open("a") as f:
        try:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise Problem("Já existe uma operação de gestão em curso.") from None
        yield


def install(p):
    if SAVED.exists():
        old=json.loads(SAVED.read_text())
        if old["PROJECT_NAME"]!=p.name or old["ENGINE"]!=p.engine:
            raise Problem("Execute uninstall antes de mudar PROJECT_NAME ou ENGINE.")
    with lock():
        uid,gid=p.engine_check()
        print(f"Motor {p.engine} | UID/GID local {os.geteuid()}:{os.getegid()} | contentores de escrita {uid}:{gid}")
        p.prepare()
        p.authorize()
        data=get_state(p,initial=True)
        p.render()
        apply(p,data["current"])
        save(SAVED,dict(p.env,ENGINE=p.engine))
        schedule.setup(p)
        schedule.report(p)
    print("A verificar o site. A primeira sincronização pode demorar.")
    if not ready(p,data["current"],seconds=60):
        display(p)
        raise Problem("Serviço instalado sem resposta válida em /. Verifique ./manage.sh logs, a pasta e index.html. As tentativas vão continuar.")
    print("Site ativo. HTTP OK. Porta",p.env["HTTP_PORT"])


def uninstall(p):
    with lock():
        schedule.remove(p)
        if p.store.exists():
            p.compose(get_state(p)["current"],"down")
        SAVED.unlink(missing_ok=True)
        p.store.unlink(missing_ok=True)
    print("Serviço removido. Conservados repo/, secrets/, ficheiro local de desbloqueio e imagens. Pode revogar a chave no GitHub.")


def main(action):
    if action in ("help","-h","--help"):
        print(HELP)
        return
    if action=="validate":
        p=Project(read_env(ROOT/".env"))
        print("Configuração válida.",p.name,p.env["PUBLISH_DIR"],"via","SSH" if p.private else "HTTPS")
        return
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+",str(ROOT)):
        raise Problem("Use um caminho sem espaços, por exemplo ~/Static_Site_GitHub_Kiri.")
    for path in (ROOT,ROOT/"manage.sh",ROOT/".env",ROOT/"config",
                 ROOT/"config/manager",ROOT/"config/nginx",ROOT/"config/git-sync"):
        st=path.lstat()
        if path.is_symlink() or st.st_uid!=os.geteuid() or st.st_mode & 0o002:
            raise Problem(f"Extraia a versão User como utilizador atual numa pasta nova. Verifique o proprietário e as permissões de {path}.")
    folder(STATE,0o700)
    if action in ("setup","public-key","test-auth","rotate-key"):
        p=Project(read_env(ROOT/".env"))
        if action=="setup":
            return install(p)
        if action=="public-key":
            return p.show_key()
        with lock():
            p.prepare()
            if action=="rotate-key":
                return p.authorize(True)
            return p.test_auth()
    if not SAVED.exists():
        raise Problem("Execute ./manage.sh setup para instalar o serviço.")
    p=Project(json.loads(SAVED.read_text()))
    if action=="uninstall":
        return uninstall(p)
    if action=="status":
        return display(p)
    images=get_state(p)["current"]
    if action=="check-nginx":
        p.compose(images,"exec","-T","web","nginx","-v")
        return
    if action=="logs":
        p.compose(images,"logs","-f","--tail","100",timeout=None)
        return
    with lock():
        if action in ("start","restart"):
            p.engine_check()
            apply(p,images)
            if action=="restart":
                p.compose(images,"restart")
        elif action=="stop":
            p.compose(images,"stop")
        elif action=="sync":
            if not active(p):
                raise Problem("Serviço parado. Execute ./manage.sh start.")
            if p.compose(images,"kill","-s","SIGHUP","sync",check=False):
                p.compose(images,"restart","sync")
            print("Sincronização pedida. Consulte ./manage.sh status ou logs.")
        elif action in ("_scheduled","update","check-updates","rollback"):
            if action=="_scheduled":
                if p.env["AUTO_UPDATE"]!="true" or not schedule.due(p) or not active(p):
                    return
            if action!="check-updates" and not active(p):
                raise Problem("Inicie o serviço antes de atualizar ou reverter.")
            p.engine_check()
            update(p,action)
        else:
            raise Problem("Comando desconhecido. Execute ./manage.sh help.")


if __name__=="__main__":
    os.umask(0o077)
    try:
        if len(sys.argv)>2:
            raise Problem("Use ./manage.sh help para consultar os comandos.")
        main(sys.argv[1] if len(sys.argv)>1 else "help")
    except KeyboardInterrupt:
        print("\nOperação interrompida.",file=sys.stderr)
        sys.exit(130)
    except (Problem,Invalid,OSError,sp.SubprocessError,ValueError,KeyError) as exc:
        print("Erro:",exc,file=sys.stderr)
        sys.exit(1)
