"""Configuração desejada. A leitura e o planeamento não alteram a instalação."""
from copy import deepcopy
from dataclasses import dataclass
import ipaddress
import json
import os
import re
import stat

from project import ROOT, STATE, Project, Problem, read_env, validate_env

FILE = ROOT / "routes.json"
SAVED = STATE / "settings.json"
GIT_FIELDS = {"git_repo", "git_branch", "publish_dir"}
LAN = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


@dataclass(frozen=True)
class Proxy:
    key: str
    path: str
    enabled: bool
    upstream: str
    strip_prefix: bool


def upstream(value):
    # O Nginx valida a configuração sem rede. Usar um destino literal, sem DNS
    # nem variáveis, para que o cliente nunca possa escolher o servidor.
    match = re.fullmatch(r"http://([0-9.]{7,15}):([1-9][0-9]{0,4})/?", value)
    if match and int(match[2]) <= 65535:
        try:
            address = ipaddress.IPv4Address(match[1])
        except ValueError:
            pass
        else:
            if any(address in network for network in LAN):
                return f"http://{address}:{match[2]}"
    raise Problem("Use upstream no formato http://IPv4:porta com um IPv4 privado da rede local.")


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise Problem("Propriedade JSON repetida.")
        obj[key] = value
    return obj


def read_routes(path=FILE):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o022 or info.st_size > 1024 * 1024):
        raise Problem("Verifique proprietário, permissões e tamanho de routes.json (máximo 1 MiB).")
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise Problem("JSON inválido em routes.json.") from None
    if not isinstance(doc, dict):
        raise Problem("routes.json deve conter um objeto.")
    return doc


def retention(value):
    if type(value) is not int or not 1 <= value <= 30:
        raise Problem("keep_previous deve ser um inteiro entre 1 e 30.")
    return value


def configure(p, doc):
    if set(doc) - {"defaults", "routes"} or not isinstance(doc.get("routes"), list):
        raise Problem("Indique uma lista routes e, opcionalmente, defaults.")
    defaults = doc.get("defaults", {})
    if not isinstance(defaults, dict) or set(defaults) - {"keep_previous"}:
        raise Problem("Em defaults só é permitido keep_previous.")
    p.keep = retention(defaults.get("keep_previous", 1))
    paths = {"/"}
    for index, row in enumerate(doc["routes"], 1):
        if not isinstance(row, dict) or row.get("type", "git") not in ("git", "proxy"):
            raise Problem(f"Tipo de rota inválido na entrada {index}.")
        proxy = row.get("type") == "proxy"
        required = {"id", "path"} | ({"upstream"} if proxy else GIT_FIELDS)
        optional = {"type", "enabled"} | ({"strip_prefix"} if proxy else
                                           {"sync_interval", "spa_mode", "keep_previous"})
        if set(row) - required - optional or any(not isinstance(row.get(k), str) for k in required):
            raise Problem(f"Rota {index} com campos desconhecidos, ausentes ou inválidos.")
        key = row["id"]
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,38}", key) or key in p.sites or key in p.proxies:
            raise Problem(f"Identificador inválido, reservado ou repetido na rota {index}.")
        path = row["path"].removesuffix("/") + "/"
        if (len(path) > 512 or not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)+", path)
                or path in paths):
            raise Problem(f"Caminho inválido ou duplicado na rota {key}.")
        paths.add(path)
        enabled = row.get("enabled", True)
        if type(enabled) is not bool:
            raise Problem(f"enabled deve ser booleano em {key}.")
        if proxy:
            strip = row.get("strip_prefix", True)
            if type(strip) is not bool:
                raise Problem(f"strip_prefix deve ser booleano em {key}.")
            p.proxies[key] = Proxy(key, path, enabled, upstream(row["upstream"]), strip)
            continue
        spa = row.get("spa_mode", p.spa)
        interval = row.get("sync_interval", p.interval)
        if type(spa) is not bool or not isinstance(interval, str):
            raise Problem(f"Tipos inválidos em spa_mode ou sync_interval de {key}.")
        env = dict(p.env, GIT_REPO=row["git_repo"], GIT_BRANCH=row["git_branch"],
                   PUBLISH_DIR=row["publish_dir"], SYNC_INTERVAL=interval, SPA_MODE=str(spa).lower())
        site = Project(validate_env(env), key=key, path=path)
        if any(other.sid == site.sid for other in p.sites.values()):
            raise Problem("Conflito entre áreas de dados das origens.")
        site.enabled = enabled
        site.keep = retention(row.get("keep_previous", p.keep))
        p.sites[key] = site
    p.document = doc


def installed():
    if not SAVED.exists():
        return None
    return from_snapshot(json.loads(SAVED.read_text()))


def from_snapshot(settings):
    env = dict(settings)
    doc = env.pop("_routes", None)
    version = env.pop("_format", 1)
    if version not in (1, 2):
        raise Problem("Formato de instalação desconhecido.")
    p = Project(validate_env(env), doc)
    p.legacy = version == 1
    return p


def snapshot(p):
    return dict(p.env, ENGINE=p.engine, _format=2, _routes=p.document)


def desired(old=None, document=None):
    if document is None:
        document = read_routes()
        if document is None and old and len(old.routes) > 1:
            raise Problem('Falta routes.json. Restaure-o ou use {"routes": []} para remover todas as rotas.')
    return Project(read_env(ROOT / ".env"), document)


def change(doc, command, key, values=None):
    doc = deepcopy(doc if doc is not None else {"routes": []})
    entries = doc["routes"]
    if command == "add":
        entries.append(dict(values, id=key))
        return doc
    for row in entries:
        if row["id"] == key:
            if command == "remove":
                entries.remove(row)
            elif command in ("enable", "disable"):
                row["enabled"] = command == "enable"
            else:
                raise Problem("Operação desconhecida.")
            return doc
    raise Problem("Rota adicional inexistente.")
