"""Atualizações de imagens por projeto. Apenas as referências locais aprovadas são executadas."""
import http.client
import json
import re
import subprocess as sp
import time
import urllib.request
from project import Problem, save

REMOTE = {"web":"nginx", "publish":"python", "sync":"registry.k8s.io/git-sync/git-sync"}
DEFAULT = {"web":"1.30-trixie","publish":"3.13-slim-trixie","sync":"v4.8.1"}
GITHUB = "https://api.github.com/repos/kubernetes/git-sync/releases?per_page=100"
NGINX = "https://raw.githubusercontent.com/docker-library/official-images/master/library/nginx"


def fetch(url):
    req = urllib.request.Request(url,headers={"User-Agent":"static-site-manager/1"})
    with urllib.request.urlopen(req,timeout=20) as res:
        return res.read(2_000_000).decode("utf-8")


def newest(service, current, policy):
    if service=="publish":
        return current  # versão menor do intérprete fixada
    if service=="sync":
        now = tuple(map(int,current.lstrip("v").split(".")))
        releases = json.loads(fetch(GITHUB))
        versions = [tuple(map(int,r["tag_name"][1:].split("."))) for r in releases
                    if not r["draft"] and not r["prerelease"]
                    and re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+",r["tag_name"])]
        n = {"patch":2,"minor":1,"stable":0}[policy]
        selected = max([now]+[v for v in versions if v[:n]==now[:n]])
        return "v"+".".join(map(str,selected))
    if policy=="patch":
        return current
    now = tuple(map(int, current.split("-")[0].split(".")))
    for line in fetch(NGINX).splitlines():
        if line.startswith("Tags: ") and "stable-trixie" in line.split(": ",1)[1].split(", "):
            match = re.search(r"\b(\d+)\.(\d+)-trixie\b",line)
            if match:
                selected = tuple(map(int,match.groups()))
                if selected>now and (policy=="stable" or selected[0]==now[0]):
                    return ".".join(map(str,selected))+"-trixie"
    return current


def pin(p,service,tag):
    name = REMOTE[service]+":"+tag
    p.cli("pull",name)
    doc = json.loads(p.cli("image","inspect",name,capture=True))
    entry = doc[0] if isinstance(doc,list) else doc
    uid = entry["Id"].removeprefix("sha256:")
    if not re.fullmatch("[a-f0-9]{64}",uid):
        raise Problem("Identificador de imagem inválido para "+name)
    alias = p.unit+"-"+service+":"+uid[:20]
    p.cli("tag",name,alias)
    return dict(tag=tag,ref=alias,id=uid)


def get_state(p,initial=False):
    if p.store.exists():
        return json.loads(p.store.read_text())
    if not initial:
        raise Problem("Execute ./manage.sh setup para preparar as imagens.")
    data = {"current":{s:pin(p,s,tag) for s,tag in DEFAULT.items()}}
    save(p.store,data)
    return data


def apply(p,images):
    p.write_compose(images)
    p.compose(images,"config","--quiet")
    p.compose(images,"up","-d","--pull","never","--no-build")


def http_ok(p):
    host = p.env["BIND_IP"]
    conn = http.client.HTTPConnection("127.0.0.1" if host=="0.0.0.0" else host,
                                      int(p.env["HTTP_PORT"]),timeout=3)
    try:
        conn.request("GET","/")
        r = conn.getresponse()
        return r.status==200 and bool(r.read(1))
    except (OSError,http.client.HTTPException):
        return False
    finally:
        conn.close()

def ready(p,images,changed=(),since=0,seconds=75):
    limit = time.monotonic()+seconds
    passes = 0
    while time.monotonic()<limit:
        flags = {"publish":p.data/"web"/".status","sync":p.data/"git"/"synced"}
        fresh = all(flags[s].exists() and flags[s].lstat().st_mtime_ns>=since
                    for s in changed if s in flags)
        if fresh and http_ok(p):
            ids = p.compose(images,"ps","--status","running","-q",capture=True,timeout=20).splitlines()
            if len(set(ids))==len(images):
                passes += 1
                if passes>=2:
                    return True
            else:
                passes = 0
        else:
            passes = 0
        time.sleep(2)
    return False


def deploy(p,data,target,automatic):
    old = data["current"]
    changed = [s for s in target if target[s]["ref"]!=old[s]["ref"]]
    if not changed:
        print("As imagens estão atualizadas.")
        return
    if not http_ok(p) and automatic:
        raise Problem("O site já não responde em /. Atualização automática adiada.")
    start = time.time_ns()
    try:
        apply(p,target)
        if not ready(p,target,changed,start):
            raise Problem("Falhou a verificação de HTTP ou dos contentores após a alteração.")
    except (Problem,sp.SubprocessError,OSError,KeyboardInterrupt):
        if p.env["AUTO_ROLLBACK"]=="true" or not automatic:
            print("A restaurar as imagens anteriores.")
            apply(p,old)
            if not ready(p,old,seconds=45):
                raise Problem("A reposição requer atenção. Consulte ./manage.sh status e logs.")
            print("Imagens anteriores repostas. O site responde em /.")
        else:
            save(p.store,{"current":target,"previous":old})
        raise
    save(p.store,{"current":target,"previous":old})
    print("Publicação verificada. Imagens alteradas: "+", ".join(changed))
    # Não afeta imagens de outros projetos, nem corre um prune global.
    kept={i["ref"] for im in (target,old) for i in im.values()}
    for service,im in data.get("previous",{}).items():
        if im["ref"] not in kept and im["ref"].startswith(p.unit+"-"+service+":"):
            p.cli("image","rm",im["ref"],check=False)


def update(p,command):
    data = get_state(p)
    if command=="rollback":
        if not data.get("previous"):
            raise Problem("Ainda não há uma atualização de imagens para reverter.")
        return deploy(p,data,data["previous"],False)
    current = data["current"]
    selected = current.copy()
    issues = []
    for service,active in current.items():
        try:
            tag = newest(service,active["tag"],p.env["UPDATE_POLICY"])
            candidate = pin(p,service,tag)
        except (Problem,sp.SubprocessError,OSError,ValueError,TypeError,KeyError,IndexError) as exc:
            issues.append(f"{service}: {exc}")
            continue
        if candidate["ref"]!=active["ref"]:
            print(f"{service}: {active['tag']} -> {tag} ({candidate['id'][:12]})")
        else:
            print(f"{service}: sem alteração ({tag}).")
        selected[service] = candidate
    if command!="check-updates":
        deploy(p,data,selected,True)
    if issues:
        raise Problem("Verificações incompletas: " + " | ".join(issues))
