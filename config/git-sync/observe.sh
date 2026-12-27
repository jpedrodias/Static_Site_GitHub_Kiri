#!/bin/sh
# Manter o Git-sync em primeiro plano para receber SIGHUP. Não guardar a saída Git bruta.
set -eu
pipe=/tmp/site-sync-events
mkfifo "$pipe"
(
    while IFS= read -r line; do
        case "$line" in
            *'"msg":"updated successfully"'*|*'"msg":"update not required"'*)
                touch /git/sync-ok
                case "$line" in *'"msg":"updated successfully"'*) echo 'Revisão recebida.' ;; esac
                ;;
            *'"error":'*|*'"level":"error"'*|*'"msg":"error syncing repo'*)
                case "$line" in
                    *'Permission denied'*|*'Authentication failed'*) detail='Falha de autenticação.' ;;
                    *'Host key verification failed'*) detail='Identidade SSH não confirmada.' ;;
                    *'Could not resolve'*|*'timed out'*) detail='Falha de rede ou DNS.' ;;
                    *) detail='Erro de sincronização. Verifique a origem, a branch, a rede e as permissões.' ;;
                esac
                if printf '%s\n' "$detail" > /git/.error-new; then mv -f /git/.error-new /git/sync-error; fi
                echo "$detail" >&2
                ;;
            *'"msg":"starting up"'*) echo 'Git-sync iniciado.' ;;
        esac
    done < "$pipe"
) &
exec /git-sync "$@" > "$pipe" 2>&1
