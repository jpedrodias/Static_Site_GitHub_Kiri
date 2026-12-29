"""Atualizações de imagens por projeto. Apenas as referências locais aprovadas são executadas."""
import http.client
from concurrent.futures import ThreadPoolExecutor
import json
import re
import subprocess as sp
import time
import urllib.request
from project import Problem, save
from render import COMPOSE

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


def apply(p, images):
    from deployment import install_images
    install_images(p, images)


def http_status(p, path="/", index=None, *, check_body=True):
    host = p.env["BIND_IP"]
    conn = http.client.HTTPConnection("127.0.0.1" if host=="0.0.0.0" else host,
                                      int(p.env["HTTP_PORT"]), timeout=3)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        if response.status == 200 and check_body:
            sample = response.read(4096)
            if not sample:
                return 0
            if index is not None:
                with index.open("rb") as file:
                    if sample != file.read(4096):
                        return 0
        return response.status
    except (OSError, http.client.HTTPException):
        return 0
    finally:
        conn.close()


def http_ok(p):
    return http_status(p) == 200


def proxies_ready(p):
    # O redirecionamento sem barra e o bloqueio são locais ao Nginx.
    # Não condicionar a gestão do projeto à disponibilidade de outra aplicação.
    for route in p.proxies.values():
        if http_status(p, route.path[:-1]) != (308 if route.enabled else 404):
            return False
        if not route.enabled and http_status(p, route.path) != 404:
            return False
    return True


def probes(p, *, compare=False):
    sites = p.enabled_sites
    def probe(site):
        index = site.web / "current/index.html" if compare else None
        return http_status(p, site.path, index)
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip((s.key for s in sites), pool.map(probe, sites)))


def running(p, file=None):
    rows = p.compose(None, "ps", "--status", "running", "--services", file=file, capture=True, timeout=20)
    return set(rows.splitlines())


def stamp(path):
    try:
        return path.lstat().st_mtime_ns
    except FileNotFoundError:
        return 0


def last_ok(site):
    return max(stamp(site.git / "sync-ok"), stamp(site.git / "synced"))


def baseline(p):
    return {"http": {k for k, code in probes(p).items() if code == 200},
            "running": running(p),
            "sync": {s.key for s in p.enabled_sites if last_ok(s) > stamp(s.git / "sync-error")}}


def ready(p, images, changed=(), since=0, seconds=75, before=None):
    limit = time.monotonic() + seconds
    passes = 0
    required = p.services if before is None else before["running"] & p.services
    targets = {s.key for s in p.enabled_sites} if before is None else before["http"]
    while time.monotonic() < limit:
        codes = probes(p, compare=True)
        good = all(codes.get(key) == 200 for key in targets)
        for site in p.enabled_sites:
            if site.key not in targets:
                continue
            if "publish" in changed and "publish"+site.suffix in required:
                good &= stamp(site.web / ".status") >= since
            if "sync" in changed and (before is None or site.key in before["sync"]):
                good &= last_ok(site) >= since
        if good and required <= running(p) and proxies_ready(p):
            passes += 1
            if passes >= 2:
                return True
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
    before = baseline(p)
    if not before["http"] and automatic:
        raise Problem("Nenhuma origem Git disponível. Atualização adiada.")
    start = time.time_ns()
    try:
        apply(p,target)
        if not ready(p,target,changed,start,before=before):
            raise Problem("Falhou a verificação de HTTP ou dos contentores após a alteração.")
    except (Problem,sp.SubprocessError,OSError,KeyboardInterrupt):
        if p.env["AUTO_ROLLBACK"]=="true" or not automatic:
            print("A restaurar as imagens anteriores.")
            apply(p,old)
            if not ready(p,old,seconds=45,before=before):
                raise Problem("A reposição requer atenção. Consulte ./manage.sh status e logs.")
            print("Imagens anteriores repostas. Rotas verificadas.")
        else:
            config = COMPOSE.read_text()
            if all(f'image: "{im["ref"]}"' in config for im in target.values()):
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
