#!/bin/sh
# Executar com a conta que tem acesso ao motor, sem mudar de utilizador.
set -eu
cd -P -- "$(dirname -- "$0")"
exec python3 -IB config/manager/manage.py "$@"
