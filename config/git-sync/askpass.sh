#!/bin/sh
# A entrada binária é local e diferente para cada instalação e repositório.
# Não registar nem guardar a frase derivada. O OpenSSH lê-a no pipe.
set -eu
case "${1:-}" in
  *passphrase*) ;;
  *) exit 1 ;;
esac
test -s "$SITE_KEY_SEED"
sum=$(sha256sum < "$SITE_KEY_SEED")
printf '%s\n' "${sum%% *}"
