#!/usr/bin/env bash
# Test dymny obrazu Tunnelboxa (Mysttic/tunnelbox#20). Uruchamia kontener tak jak
# docker-compose.yml (privileged, init) i sprawdza, że:
#   - panel odpowiada na GET /api/vault, a pole version równa się plikowi VERSION;
#   - entrypoint.sh przygotował /dev/ppp dla pppd;
#   - w obrazie są programy, które uruchamiają app/connections.py i app/ipsec.py (listy
#     niżej; tests/test_packaging.py pilnuje, żeby nadążały za kodem);
#   - /diagnose.sh kończy się bez błędu.
#
# Użycie, z dowolnego katalogu: bash tests/kontener/test-dymny.sh [obraz]
# (domyślnie tunnelbox:ci). W CI biegnie w jobie obraz z .github/workflows/ci.yml, na obrazie
# zbudowanym tuż przed nim. Lokalnie, z katalogu repozytorium:
#   docker build -t tunnelbox:ci . && bash tests/kontener/test-dymny.sh
# Panel dostaje losowy port na 127.0.0.1, więc test nie gryzie się z działającym Tunnelboxem.

set -euo pipefail

# Git Bash na Windows przerabia argumenty w rodzaju /diagnose.sh na ścieżki Windows, zanim
# trafią do docker.exe. Tu to ścieżki w kontenerze, więc bez konwersji.
export MSYS_NO_PATHCONV=1

OBRAZ="${1:-tunnelbox:ci}"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
WERSJA="$(tr -d ' \t\r\n' < "$REPO/VERSION")"
KONTENER="tunnelbox-test-dymny-$$"
LIMIT_STARTU=90

# Programy, które app/connections.py i app/ipsec.py uruchamiają z PATH, oraz pppd, którego
# uruchamia openfortivpn. ps i python3 są potrzebne także /diagnose.sh.
NARZEDZIA=(ip iptables sysctl socat stdbuf openfortivpn pppd python3 ps)
# Programy strongSwana, które app/ipsec.py woła po pełnej ścieżce (CHARON_BIN, SWANCTL_BIN).
PLIKI_IPSEC=(/usr/sbin/charon-systemd /usr/sbin/swanctl)

BLEDY=0
ok() { echo "OK    $*"; }
blad() { echo "BŁĄD  $*"; BLEDY=$((BLEDY + 1)); }

# Wywołuje ją tylko trap niżej, a tego shellcheck nie widzi (SC2317, „Command appears to be
# unreachable”, opis reguły: kod wywoływany przez trap).
# shellcheck disable=SC2317
sprzatanie() {
  if [ "$BLEDY" -gt 0 ]; then
    echo "--- docker logs $KONTENER (ostatnie linie) ---"
    docker logs --tail 50 "$KONTENER" 2>&1 || true
  fi
  docker rm -f "$KONTENER" >/dev/null 2>&1 || true
}
trap sprzatanie EXIT

echo "Obraz $OBRAZ, oczekiwana wersja $WERSJA"
docker run -d --name "$KONTENER" --privileged --init -p 127.0.0.1::8080 "$OBRAZ" >/dev/null
ok "kontener $KONTENER wystartował (privileged, init)"

# port panelu na hoście, np. 127.0.0.1:32768
ADRES="$(docker port "$KONTENER" 8080/tcp | head -n 1)"

ODPOWIEDZ=""
KONIEC=$((SECONDS + LIMIT_STARTU))
while [ "$SECONDS" -lt "$KONIEC" ]; do
  if ODPOWIEDZ="$(curl -fsS --max-time 3 "http://$ADRES/api/vault" 2>/dev/null)"; then
    break
  fi
  ODPOWIEDZ=""
  if [ "$(docker inspect -f '{{.State.Running}}' "$KONTENER")" != "true" ]; then
    blad "kontener zatrzymał się, zanim panel zaczął odpowiadać"
    exit 1
  fi
  sleep 1
done
if [ -z "$ODPOWIEDZ" ]; then
  blad "panel nie odpowiedział na http://$ADRES/api/vault w ciągu ${LIMIT_STARTU} s"
  exit 1
fi

ZGLOSZONA="$(printf '%s' "$ODPOWIEDZ" | sed -n 's/.*"version": *"\([^"]*\)".*/\1/p')"
if [ "$ZGLOSZONA" = "$WERSJA" ]; then
  ok "GET /api/vault: version $ZGLOSZONA, tak jak w VERSION"
else
  blad "GET /api/vault: version '$ZGLOSZONA', a VERSION ma '$WERSJA' (odpowiedź: $ODPOWIEDZ)"
fi

if docker exec "$KONTENER" test -c /dev/ppp; then
  ok "/dev/ppp jest"
else
  blad "brak /dev/ppp: entrypoint.sh go nie utworzył, a bez niego pppd nie wstanie"
fi

for NARZEDZIE in "${NARZEDZIA[@]}"; do
  if SCIEZKA="$(docker exec "$KONTENER" sh -c 'command -v "$1"' sh "$NARZEDZIE")"; then
    ok "$NARZEDZIE: $SCIEZKA"
  else
    blad "brak programu $NARZEDZIE w obrazie"
  fi
done
for PLIK in "${PLIKI_IPSEC[@]}"; do
  if docker exec "$KONTENER" test -x "$PLIK"; then
    ok "$PLIK"
  else
    blad "brak programu $PLIK w obrazie"
  fi
done

set +e
DIAGNOZA="$(docker exec "$KONTENER" /diagnose.sh 2>&1)"
KOD=$?
set -e
echo "--- /diagnose.sh ---"
printf '%s\n' "$DIAGNOZA"
echo "---"
if [ "$KOD" -eq 0 ]; then
  ok "/diagnose.sh zakończył się bez błędu"
else
  blad "/diagnose.sh zakończył się kodem $KOD"
fi

if [ "$BLEDY" -gt 0 ]; then
  echo "Test dymny nie przeszedł: błędów $BLEDY."
  exit 1
fi
echo "Test dymny przeszedł."
