#!/bin/sh
# Brama IPsec testu (Mysttic/tunnelbox#23): charon na pierwszym planie, a konfiguracja
# z /etc/swanctl/swanctl.conf trafia do niego przez vici, gdy tylko demon zacznie odpowiadać.
# Healthcheck w compose.yml czeka na połączenie „tunnelbox” na liście swanctl --list-conns.
set -eu

(
  proby=0
  until swanctl --stats >/dev/null 2>&1; do
    proby=$((proby + 1))
    if [ "$proby" -ge 150 ]; then
      echo "brama: charon nie odpowiada przez vici od 30 s" >&2
      exit 1
    fi
    sleep 0.2
  done
  swanctl --load-all
) &

exec /usr/sbin/charon-systemd
