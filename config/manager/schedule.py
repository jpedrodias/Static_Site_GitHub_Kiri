"""Agendamento da conta. O arranque do site é assegurado por restart: unless-stopped."""
import os
from pathlib import Path
import shutil
import subprocess as sp
from datetime import datetime
from zoneinfo import ZoneInfo
from project import ROOT, STATE, BASE_ENV, Problem, atomic, ident

TIMER=STATE/"scheduler"
USER_UNITS=Path.home()/".config/systemd/user"


def quiet(*args, stdin=None):
    try:
        return sp.run(args,text=True,input=stdin,capture_output=True,env=BASE_ENV,timeout=15)
    except (OSError,sp.SubprocessError):
        return None


def ok(*args):
    r=quiet(*args)
    return r is not None and r.returncode==0


def installed():
    return TIMER.read_text().strip() if TIMER.exists() else "none"


def cron(p,enable):
    if not shutil.which("crontab"):
        return False
    if enable and Path("/run/systemd/system").is_dir() and not ok("systemctl","is-active","--quiet","cron.service"):
        return False
    result=quiet("crontab","-l")
    if result is None or (result.returncode and not result.stderr.strip().lower().startswith("no crontab for ")):
        return False
    marker="# static-site:"+ident(str(ROOT))
    previous=result.stdout
    lines=[line for line in previous.splitlines() if not line.endswith(marker)]
    if enable:
        lines.append(f"*/5 * * * * {ROOT}/manage.sh _scheduled >> {STATE}/updates.log 2>&1 {marker}")
    text="".join(line+"\n" for line in lines)
    return text==previous or (ok_write_cron(text))


def ok_write_cron(text):
    r=quiet("crontab","-",stdin=text)
    return r is not None and not r.returncode


def units(p):
    name=p.unit+"-user-update"
    header=f"# Gerido por {ROOT}/manage.sh\n"
    return {name+".service":header+f"""[Unit]
Description=Atualizar imagens de {p.name}

[Service]
Type=oneshot
WorkingDirectory={ROOT}
ExecStart={ROOT}/manage.sh _scheduled
UMask=0077
TimeoutStartSec=50min
""",name+".timer":header+f"""[Unit]
Description=Atualizar imagens de {p.name} diariamente

[Timer]
OnCalendar=*-*-* {p.env['UPDATE_TIME']}:00 {p.env['TZ']}
AccuracySec=1min
Persistent=true

[Install]
WantedBy=timers.target
"""}


def user_timer(p,enable):
    if not ok("systemctl","--user","show-environment"):
        return False
    USER_UNITS.mkdir(mode=0o700,parents=True,exist_ok=True)
    for name,value in units(p).items():
        target=USER_UNITS/name
        if target.is_symlink() or (target.exists() and not target.read_text().startswith(value.splitlines()[0]+"\n")):
            return False
    timer=p.unit+"-user-update.timer"
    if not enable:
        if not ok("systemctl","--user","disable","--now",timer):
            return False
        for name in units(p):
            (USER_UNITS/name).unlink(missing_ok=True)
        return ok("systemctl","--user","daemon-reload")
    for name,value in units(p).items():
        atomic(USER_UNITS/name,value)
    return (ok("systemctl","--user","daemon-reload") and
            ok("systemctl","--user","enable",timer) and ok("systemctl","--user","restart",timer))


def remove(p):
    choice=installed()
    if choice in ("cron","user") and not (cron if choice=="cron" else user_timer)(p,False):
        raise Problem("Não foi possível retirar a tarefa de atualização da conta. Consulte o README.")
    TIMER.unlink(missing_ok=True)


def setup(p):
    choice=installed()
    if p.env["AUTO_UPDATE"]!="true":
        remove(p)
        return
    if choice=="user" and user_timer(p,True):
        return
    if choice!="user" and cron(p,True):
        atomic(TIMER,"cron")
    elif choice!="cron" and user_timer(p,True):
        atomic(TIMER,"user")
    elif choice!="none":
        print("Não consegui renovar o agendamento existente. Consulte o README.")


def report(p):
    scheduler=installed()
    if p.env["AUTO_UPDATE"]!="true":
        print("Atualizações automáticas de imagens desativadas.")
    elif scheduler=="none":
        print("Sem cron nem systemd de utilizador disponíveis. Site e Git-sync ativos quando iniciados. "
              "Para automatizar as imagens, agende ./manage.sh update ou ative um destes serviços e repita setup.")
    else:
        print(f"Atualização de imagens via {scheduler} às {p.env['UPDATE_TIME']} ({p.env['TZ']}).")
        if scheduler=="user":
            r=quiet("loginctl","show-user",str(os.getuid()),"-p","Linger","--value")
            if r is None or r.stdout.strip()!="yes":
                print("Sem linger confirmado, o timer pode depender da sessão. O site não depende da sessão.")


def due(p):
    now=datetime.now(ZoneInfo(p.env["TZ"]))
    stamp=STATE/"last-check"
    today=now.date().isoformat()
    if stamp.exists() and stamp.read_text()==today:
        return False
    if installed()=="cron" and now.strftime("%H:%M")<p.env["UPDATE_TIME"]:
        return False
    atomic(stamp,today)
    print(now.isoformat(),"Verificação de imagens.")
    return True

def healthy(p):
    if installed() == "cron":
        result = quiet("crontab", "-l")
        return (result is not None and result.returncode == 0
                and f"{ROOT}/manage.sh _scheduled " in result.stdout
                and (not Path("/run/systemd/system").is_dir() or ok("systemctl", "is-active", "--quiet", "cron.service")))
    return installed() == "user" and ok("systemctl", "--user", "is-active", "--quiet", p.unit+"-user-update.timer")
