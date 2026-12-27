"""Geração determinística a partir de valores validados. Sem acesso ao motor."""
import re
from string import Template

from project import ROOT, STATE, Problem, atomic, folder, ident
from publish import components

NGINX = STATE / "nginx/nginx.conf"
COMPOSE = ROOT / "compose.yml"
SSH_ENV = """      GITSYNC_SSH_KEY_FILE: /run/site-ssh/deploy_key
      SSH_ASKPASS: /etc/site-sync/askpass.sh
      SSH_ASKPASS_REQUIRE: "force"
      SITE_KEY_SEED: /run/site-seed/unlock.bin
      LC_ALL: C
      GITSYNC_SSH_KNOWN_HOSTS: "true"
      GITSYNC_SSH_KNOWN_HOSTS_FILE: /etc/site-sync/known_hosts
      GIT_SSH_COMMAND: "ssh -F /dev/null -o BatchMode=no -o PreferredAuthentications=publickey -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no -o NumberOfPasswordPrompts=1 -o IdentitiesOnly=yes -o IdentityAgent=none -o HostKeyAlgorithms=ssh-ed25519 -o ConnectTimeout=15"
"""


def relative(path):
    return "./" + path.relative_to(ROOT).as_posix()


def source_values(site):
    mounts = ""
    if site.private:
        if not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(site.unlock)):
            raise Problem("Use um diretório pessoal com um caminho simples.")
        mounts = "\n".join(f'      - "{src}:{dest}:ro"' for src, dest in (
            (relative(site.keys), "/run/site-ssh"), (site.unlock, "/run/site-seed"),
            ("./config/git-sync/askpass.sh", "/etc/site-sync/askpass.sh"),
            ("./config/git-sync/known_hosts", "/etc/site-sync/known_hosts")))
    partial = site.env["PUBLISH_DIR"] != "./"
    sync_code = (ROOT/"config/git-sync/observe.sh").read_text()
    if site.private:
        # Os bind mounts de ficheiros individuais conservam o inode antigo após os.replace.
        sync_code += "".join((ROOT/"config/git-sync"/name).read_text()
                             for name in ("askpass.sh", "known_hosts"))
    return dict(site.env, SITE_ID=site.sid, SUFFIX=site.suffix, KEEP=site.keep,
                GIT_TREE=relative(site.git), WEB_TREE=relative(site.web),
                RUN_UID=site.uid, RUN_GID=site.gid, SSH_MOUNTS=mounts,
                PUBLISH_CODE=ident((ROOT/"config/manager/publish.py").read_text()),
                SYNC_CODE=ident(sync_code),
                SSH_ENV=SSH_ENV if site.private else "",
                PARTIAL_FILTER="blob:none" if partial else "",
                SPARSE_FILE="/etc/site-sync/sparse-checkout" if partial else "",
                PARTIAL_CONFIG="remote.origin.promisor:true,remote.origin.partialclonefilter:blob:none" if partial else "")


def compose_text(p, images):
    header, pair, web = (ROOT / "config/compose.yml.in").read_text().split("# @SOURCE@\n")
    refs = {k.upper()+"_IMAGE": v["ref"] for k, v in images.items()}
    blocks = [Template(header).substitute(p.env)]
    for site in sorted(p.enabled_sites, key=lambda s: s.suffix):
        blocks.append(Template(pair).substitute(source_values(site), **refs))
    blocks.append(Template(web).substitute(p.env, SITE_ID=p.sid, **refs))
    return "".join(blocks)


def locations(site):
    path = site.path
    lines = []
    if not site.enabled:
        return [f"location = {path[:-1]} {{ return 404; }}",
                f"location {path} {{ return 404; }}"]
    if site.suffix:
        lines.append(f"location = {path[:-1]} {{ return 308 {path}$is_args$args; }}")
        root = f"/srv/routes/{site.sid}/current/"
        mapping = f"alias {root};"
    else:
        root = "/srv/site/current/"
        mapping = "root /srv/site/current;"
    # Testar o índice antes do fallback. Nunca redirecionar internamente para a rota pai.
    fallback = path + "index.html" if site.spa else "=404"
    lines += [f"location {path} {{", f"    {mapping}",
              f"    if (!-f {root}index.html) {{ return 503; }}",
              f"    try_files $uri $uri/ {fallback};", "}"]
    return lines


def nginx_text(p):
    lines = [line for s in sorted(p.sites.values(), key=lambda s: s.path)
             for line in locations(s)]
    template = (ROOT / "config/nginx/nginx.conf.in").read_text()
    return template.replace("@LOCATIONS@", "\n".join("        " + line for line in lines))


def prepare(p):
    folder(NGINX.parent, 0o755)
    for site in p.enabled_sites:
        site.prepare()
        parts = components(site.env["PUBLISH_DIR"])
        sparse = "/" + "/".join(parts) + "/**\n" if parts else "/*\n"
        for name, value in (("passwd", site.passwd()), ("sparse-checkout", sparse)):
            path = site.meta / name
            if path.is_symlink():
                raise Problem("Ligação simbólica em configuração gerada.")
            if not path.exists() or path.read_text() != value:
                atomic(path, value, 0o644)
