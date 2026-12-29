"""Configuração validada, autenticação GitHub e arranque do projeto."""
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import hashlib
import ipaddress
import json
import os
import re
import shutil
import stat
import subprocess as sp
import sys
import tempfile
import shlex


from publish import components, Invalid

def set_root(root):
    """Selecionar a instalação antes de importar os módulos que usam estes caminhos."""
    global ROOT, STATE, KNOWN
    ROOT = root
    STATE = ROOT / ".state"
    KNOWN = ROOT / "config/git-sync/known_hosts"


set_root(Path(__file__).resolve().parents[2])
VALUES = {"PROJECT_NAME", "GIT_REPO", "GIT_BRANCH", "SYNC_INTERVAL", "PUBLISH_DIR",
          "HTTP_PORT", "BIND_IP", "SPA_MODE", "AUTO_UPDATE", "UPDATE_TIME", "TZ",
          "UPDATE_POLICY", "AUTO_ROLLBACK", "ENGINE"}
BASE_ENV = {k:v for k,v in os.environ.items() if k in (
    "PATH","HOME","USER","LOGNAME","XDG_RUNTIME_DIR","XDG_CONFIG_HOME","XDG_DATA_HOME",
    "DBUS_SESSION_BUS_ADDRESS","KIRI_SOCKET","DOCKER_HOST","DOCKER_CONFIG","DOCKER_CONTEXT",
    "DOCKER_TLS_VERIFY","DOCKER_CERT_PATH","SSL_CERT_FILE","SSL_CERT_DIR",
    "HTTPS_PROXY","HTTP_PROXY","NO_PROXY","https_proxy","http_proxy","no_proxy")}
BASE_ENV.update(LANG="C.UTF-8", LC_ALL="C.UTF-8")
BASE_ENV.setdefault("PATH",os.defpath)
BASE_ENV.setdefault("HOME",str(Path.home()))


class Problem(Exception):
    pass


def cmd(*args, capture=False, check=True, env=None, timeout=600, silent=False):
    r = sp.run(list(map(str, args)), env=env or BASE_ENV, text=True, timeout=timeout,
               stdout=sp.PIPE if capture or silent else None, stderr=sp.PIPE if silent else None, check=check)
    return r.stdout.strip() if capture else r.returncode


def atomic(path, value, mode=0o600):
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(value)
            os.fchmod(f.fileno(), mode)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def save(path, data):
    atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def read_env(path):
    env = {}
    for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if line.strip() and not line.lstrip().startswith("#"):
            key, eq, value = line.partition("=")
            if not eq or key not in VALUES or key in env or value != value.strip():
                raise Problem(f"Linha {n} do .env inválida. Use NOME=valor, sem aspas nem duplicados.")
            env[key] = value
    return validate_env(env)


def validate_env(env):
    missing = VALUES - env.keys()
    if set(env) - VALUES or any(type(v) is not str for v in env.values()):
        raise Problem("Parâmetros desconhecidos ou de tipo inválido.")
    if missing:
        raise Problem("Falta no .env: " + ", ".join(sorted(missing)))
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,38}", env["PROJECT_NAME"]):
        raise Problem("PROJECT_NAME deve usar letras minúsculas, algarismos ou hífen e começar por uma letra.")
    repo = env["GIT_REPO"]
    if not re.fullmatch(r"(?:git@github\.com:|https://github\.com/)[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+\.git",repo):
        raise Problem("Use git@github.com:dono/repo.git ou https://github.com/dono/repo.git, sem credenciais.")
    if repo.rsplit("/", 1)[-1][:-4] in (".", "..") or len(repo) > 512:
        raise Problem("Nome de repositório inválido.")
    if repo.endswith("proprietario/projeto.git"):
        raise Problem("Substitua o GIT_REPO de exemplo no .env pelo seu repositório.")
    branch = env["GIT_BRANCH"]
    if (not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./-]*",branch) or ".." in branch or
            branch.endswith(".") or any(not part or part.startswith(".") or
            part.endswith(".lock") for part in branch.split("/"))):
        raise Problem("GIT_BRANCH inválido. Indique o nome da branch, por exemplo main.")
    parts = components(env["PUBLISH_DIR"])
    env["PUBLISH_DIR"] = "./" + "/".join(parts)
    period = re.fullmatch(r"([1-9][0-9]{0,5})([smh])",env["SYNC_INTERVAL"])
    if not period or (period[2]=="s" and int(period[1])<10):
        raise Problem("SYNC_INTERVAL inválido. Use pelo menos 10s, por exemplo 60s ou 5m.")
    if not re.fullmatch(r"[1-9][0-9]{0,4}",env["HTTP_PORT"]) or int(env["HTTP_PORT"])>65535:
        raise Problem("HTTP_PORT inválido.")
    try:
        ipaddress.IPv4Address(env["BIND_IP"])
        if not re.fullmatch(r"[A-Za-z0-9_+/-]+",env["TZ"]):
            raise ValueError()
        ZoneInfo(env["TZ"])
    except (ValueError,ZoneInfoNotFoundError):
        raise Problem("Verifique BIND_IP (IPv4), TZ e o pacote tzdata.") from None
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",env["UPDATE_TIME"]):
        raise Problem("Use UPDATE_TIME=HH:MM, por exemplo 03:00.")
    for key in ("AUTO_ROLLBACK","AUTO_UPDATE","SPA_MODE"):
        if env[key] not in ("true","false"):
            raise Problem(f"{key} deve ser true ou false.")
    if env["UPDATE_POLICY"] not in ("patch","minor","stable"):
        raise Problem("UPDATE_POLICY deve ser patch, minor ou stable.")
    if env["ENGINE"] not in ("auto","kiri","docker"):
        raise Problem("ENGINE deve ser auto, kiri ou docker.")
    return env


def folder(path, mode):
    path.mkdir(mode=mode,exist_ok=True)
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise Problem("Era esperada uma pasta sem ligações simbólicas: "+str(path))
    if path.stat().st_uid != os.geteuid():
        raise Problem(f"A conta atual não é proprietária de {path}. Extraia a versão User numa pasta nova em casa.")
    path.chmod(mode)


def ident(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def ssh_options(identity):
    return ["ssh","-F","/dev/null","-o","BatchMode=no","-o","IdentitiesOnly=yes",
            "-o","PreferredAuthentications=publickey","-o","IdentityAgent=none",
            "-o","PasswordAuthentication=no","-o","KbdInteractiveAuthentication=no",
            "-o","NumberOfPasswordPrompts=1","-o","StrictHostKeyChecking=yes",
            "-o","HostKeyAlgorithms=ssh-ed25519","-o","ConnectTimeout=15",
            "-o","UserKnownHostsFile="+str(KNOWN),"-i",str(identity)]


class Project:
    def __init__(self, env, document=None, *, key="main", path="/"):
        self.key, self.path = key, path
        self.enabled, self.legacy, self.keep = True, False, 1
        self.spa = env["SPA_MODE"] == "true"
        self.interval = env["SYNC_INTERVAL"]
        self.suffix = "" if key == "main" else "-" + key
        self.env = env
        self.name = env["PROJECT_NAME"]
        self.unit = "static-web-" + self.name
        self.engine = env["ENGINE"]
        if self.engine == "auto":
            self.engine = "kiri" if shutil.which("kiri") else "docker"
        self.repo = env["GIT_REPO"]
        self.private = self.repo.startswith("git@")
        self.sid = ident("\n".join(env[k] for k in ("GIT_REPO","GIT_BRANCH","PUBLISH_DIR")))
        if self.suffix:
            self.sid = ident(key + "\n" + self.sid)
            self.data = ROOT/"repo/sources"/self.sid
            self.web = ROOT/"repo/published"/self.sid
        else:
            self.data = ROOT/"repo"/self.sid
            self.web = self.data/"web"
        self.git = self.data/"git"
        self.meta = STATE/"sources"/self.sid
        self.keys = ROOT/"secrets"/ident(self.repo)
        installation = ident(str(ROOT)+"\n"+self.repo)
        self.unlock = Path.home()/".local/share/static-web"/installation
        self.seed = self.unlock/"unlock.bin"
        self.store = STATE/"images.json"
        self.uid,self.gid = os.geteuid(),os.getegid()

        self.sites = {key: self}
        self.proxies = {}
        self.document = {"routes": []}
        if document is not None:
            from routes import configure
            configure(self, document)

    @property
    def routes(self):
        return self.sites | self.proxies

    @property
    def enabled_sites(self):
        return [s for s in self.sites.values() if s.enabled]

    @property
    def services(self):
        return {"web"} | {role + s.suffix for s in self.enabled_sites for role in ("sync", "publish")}

    def prepare(self):
        for d in (ROOT/"repo", ROOT/"repo/sources", ROOT/"secrets", self.keys,
                  self.data, STATE/"sources", self.meta):
            folder(d,0o700)
        for d in (ROOT/"repo/published", self.git, self.web):
            folder(d,0o755)
        if self.private:
            self.unlock.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
            folder(self.unlock,0o700)
            helper = KNOWN.parent/"askpass.sh"
            if not os.access(helper,os.X_OK):
                helper.chmod(0o755)

    def engine_check(self):
        if not shutil.which(self.engine):
            raise Problem(f"Não encontrei {self.engine} no PATH da sua conta. Confirme ENGINE no .env.")
        self.cli("compose","version",capture=True)
        info=self.cli("info",capture=True,timeout=30,silent=True)
        if self.engine=="docker" and re.search(r"(?m)^\s*(?:name=)?rootless\s*$",info):
            # Num daemon Docker rootless, o UID 0 no namespace corresponde ao utilizador local.
            self.uid,self.gid=0,0
        if self.engine=="docker" and re.search(r"(?m)^\s*userns\s*$",info):
            raise Problem("Este projeto requer bind mounts com correspondência de UID. O Docker usa userns-remap.")
        for site in self.sites.values():
            site.uid, site.gid, site.engine = self.uid, self.gid, self.engine
        return [self.uid,self.gid]

    def passwd(self):
        passwd = "root:x:0:0:root:/tmp:/bin/sh\n"
        if self.uid:
            passwd += f"site:x:{self.uid}:{self.gid}:site:/tmp:/bin/sh\n"
        return passwd

    def cli(self, *args, **kw):
        return cmd(self.engine,*args,**kw)

    def compose_text(self, images):
        from render import compose_text
        return compose_text(self, images)

    def compose(self, images, *args, file=None, **kw):
        return self.cli("compose","--project-name",self.unit,"--env-file","/dev/null","--project-directory",ROOT,
                        "-f",file or ROOT/"compose.yml",*args,**kw)

    def askpass(self):
        if not self.seed.is_file() or self.seed.is_symlink() or self.seed.stat().st_size != 64:
            raise Problem("Falta a chave local de desbloqueio. Restaure o ficheiro ou use rotate-key.")
        if self.seed.stat().st_uid != os.geteuid() or self.seed.stat().st_mode & 0o077:
            raise Problem("O ficheiro de desbloqueio deve pertencer à conta atual e ter o modo 0600.")
        return dict(BASE_ENV,SSH_ASKPASS=str(KNOWN.parent/"askpass.sh"),
                    SSH_ASKPASS_REQUIRE="force",SITE_KEY_SEED=str(self.seed),LC_ALL="C")

    def generate(self, stem):
        encrypted = self.keys/stem
        public = self.keys/(stem+".pub")
        if encrypted.is_symlink() or public.is_symlink():
            raise Problem("Ligação simbólica em credenciais SSH.")
        if encrypted.exists():
            self.askpass()
            return False
        if public.exists():
            raise Problem("Falta a chave cifrada. Restaure a cópia ou use rotate-key.")
        if not self.seed.exists():
            with os.fdopen(os.open(self.seed,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as fd:
                fd.write(os.urandom(64))
        # OpenSSH pede a frase através de um pipe. Não passa em argv, pelo
        # .env ou pelas variáveis de ambiente e a chave nasce cifrada.
        with tempfile.TemporaryDirectory(dir=self.keys) as d:
            key = Path(d)/"key"
            env = self.askpass()
            sp.run(["ssh-keygen","-q","-t","ed25519","-a","64","-C",self.unit,"-f",str(key)],
                   env=env,stdin=sp.DEVNULL,start_new_session=True,timeout=30,check=True)
            test = sp.run(["ssh-keygen","-y","-P","","-f",str(key)],env=env,
                          stdin=sp.DEVNULL,stderr=sp.DEVNULL,stdout=sp.DEVNULL,timeout=10)
            if test.returncode==0:
                raise Problem("Falha ao proteger a chave SSH.")
            result=cmd("ssh-keygen","-y","-f",key,capture=True,env=env,timeout=20)
            if result.split()[:2]!=key.with_suffix(".pub").read_text().split()[:2]:
                raise Problem("Par de chaves inválido.")
            key.chmod(0o600)
            os.replace(key,encrypted)
            atomic(public,key.with_suffix(".pub").read_text(),0o600)
        return True

    def show_key(self, stem="deploy_key"):
        pub = self.keys/(stem+".pub")
        if not self.private or pub.is_symlink() or not pub.is_file():
            raise Problem("Não há chave para este repositório. Verifique GIT_REPO e execute setup com SSH.")
        value = pub.read_text().strip()
        if not re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/=]+ [a-z0-9-]+",value):
            raise Problem("Chave pública inválida.")
        print(value)

    def test_auth(self, stem="deploy_key", quiet=False):
        env=dict(BASE_ENV,GIT_TERMINAL_PROMPT="0",GIT_CONFIG_NOSYSTEM="1",
                 GIT_CONFIG_GLOBAL="/dev/null",GIT_ALLOW_PROTOCOL="ssh:https")
        if self.private:
            if (self.keys/stem).is_symlink() or not (self.keys/stem).is_file():
                raise Problem("Execute ./manage.sh setup para gerar e autorizar a chave.")
            env.update(self.askpass())
            env["GIT_SSH_COMMAND"]=shlex.join(ssh_options(self.keys/stem))
        git_args=["ls-remote","--exit-code","--heads",self.repo,"refs/heads/"+self.env["GIT_BRANCH"]]
        if shutil.which("git"):
            with tempfile.TemporaryDirectory() as d:
                rc=cmd("git","-C",d,*git_args,env=env,check=False,timeout=60,silent=True)
        else:
            from images import DEFAULT, REMOTE
            self.engine_check()
            self.meta.mkdir(mode=0o700,parents=True,exist_ok=True)
            if not (self.meta/"passwd").exists():
                atomic(self.meta/"passwd", self.passwd(), 0o644)
            opts=["run","--rm","--user",f"{self.uid}:{self.gid}","--cap-drop=ALL",
                  "--entrypoint","/usr/bin/git","-v",f"{self.meta}/passwd:/etc/passwd:ro",
                  "-e","GIT_TERMINAL_PROMPT=0"]
            if self.private:
                ssh=ssh_options("/run/site-ssh/"+stem)
                ssh[ssh.index("UserKnownHostsFile="+str(KNOWN))]="UserKnownHostsFile=/etc/site-sync/known_hosts"
                opts.extend(["-v",f"{KNOWN.parent}:/etc/site-sync:ro","-v",f"{self.keys}:/run/site-ssh:ro",
                             "-v",f"{self.unlock}:/run/site-seed:ro","-e","SSH_ASKPASS=/etc/site-sync/askpass.sh",
                             "-e","SSH_ASKPASS_REQUIRE=force","-e","SITE_KEY_SEED=/run/site-seed/unlock.bin",
                             "-e","GIT_SSH_COMMAND="+shlex.join(ssh)])
            rc=self.cli(*opts,REMOTE["sync"]+":"+DEFAULT["sync"],*git_args,check=False,timeout=300,silent=True)
        if rc==2:
            raise Problem("Repositório acessível mas a branch indicada não existe.")
        if rc:
            raise Problem("O Git não conseguiu ler o repositório. Verifique endereço, rede e autorização da chave. Repita o comando depois de corrigir.")
        if not quiet:
            print("Leitura do repositório confirmada.")

    def authorize(self, rotate=False):
        if not self.private:
            if rotate:
                raise Problem("O endereço HTTPS público não usa uma Deploy Key.")
            return self.test_auth()
        stem = "pending" if rotate else "deploy_key"
        created = self.generate(stem)
        print("No GitHub, em Settings > Deploy keys > Add deploy key, adicione esta chave.")
        print("Deixe 'Allow write access' desmarcado. Partilhe apenas a linha seguinte.\n")
        self.show_key(stem)
        print()
        if (created or rotate) and sys.stdin.isatty():
            input("Prima Enter após a autorização ou Ctrl+C para retomar mais tarde com o mesmo comando. ")
        self.test_auth(stem)
        if rotate:
            for ext in ("",".pub"):
                os.replace(self.keys/("pending"+ext),self.keys/("deploy_key"+ext))
            print("A nova chave está ativa. Remova a anterior do GitHub após confirmar a sincronização.")
