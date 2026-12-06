"""Prawdziwy tunel IPsec przez bramę strongSwan (Mysttic/tunnelbox#23).

Kontenery stawia tests/ipsec/compose.yml: brama strongSwan (IKEv2, klucz współdzielony,
pula adresów wirtualnych), za nią serwer TCP w osobnej sieci i Tunnelbox zbudowany z tego
repozytorium. Test idzie drogą użytkownika przez API panelu: sejf, profil IPsec
z przekierowaniem portu, połączenie i ruch przez przekierowany port aż do serwera.

Test tunelu włącza zmienna TUNNELBOX_IPSEC_PANEL z adresem panelu z compose.yml. Bez niej
(zwykłe `python -m pytest tests -q`) się pomija. W CI ustawia ją job „Tunel IPsec
(strongSwan)” w .github/workflows/ci.yml, a polecenia do uruchomienia lokalnego są
w nagłówku compose.yml. Zgodność plików bramy i compose z tym testem sprawdza się zawsze.
"""

import ipaddress
import json
import os
import pathlib
import re
import socket
import time
import urllib.error
import urllib.request

import pytest

KATALOG = pathlib.Path(__file__).parent
PANEL = os.environ.get("TUNNELBOX_IPSEC_PANEL", "").rstrip("/")

# port 13391 kontenera Tunnelboxa wystawiony na hoście (compose.yml)
PRZEKIEROWANIE = ("127.0.0.1", 25271)
PORT_LOKALNY = 13391

BRAMA = "10.231.1.2"
ID_BRAMY = "brama.tunnelbox.test"
ID_KLIENTA = "klient.tunnelbox.test"
PSK = "klucz-testowy-tunelu-ipsec"
SIEC_ZA_BRAMA = "10.231.2.0/24"
SERWER = "10.231.2.10"
PORT_SERWERA = 7000
PULA = ipaddress.ip_network("10.231.3.0/24")

HASLO_SEJFU = "haslo-testu-ipsec"
NAZWA_PROFILU = "Test IPsec (strongSwan)"
WIADOMOSC = "ping przez tunel IPsec"

# INITIATE_TIMEOUT (75 s) i czekanie na vici (20 s) z app/ipsec.py, z zapasem na wolny runner
LIMIT_POLACZENIA = 150
LIMIT_ROZLACZENIA = 30
LIMIT_ROZMOWY = 45
AKTYWNE = {"connecting", "connected", "disconnecting"}


def api(metoda: str, sciezka: str, dane: dict | None = None, token: str | None = None,
        oczekiwany: int = 200):
    """Jedno wywołanie API panelu. Inny kod HTTP niż oczekiwany kończy test z treścią odpowiedzi."""
    naglowki = {"Content-Type": "application/json"}
    if token:
        naglowki["X-Auth"] = token
    zadanie = urllib.request.Request(
        PANEL + sciezka, method=metoda, headers=naglowki,
        data=None if dane is None else json.dumps(dane).encode())
    try:
        with urllib.request.urlopen(zadanie, timeout=30) as odpowiedz:
            kod, tresc = odpowiedz.status, odpowiedz.read()
    except urllib.error.HTTPError as e:
        kod, tresc = e.code, e.read()
    assert kod == oczekiwany, f"{metoda} {sciezka}: HTTP {kod}: {tresc[:500]!r}"
    return json.loads(tresc) if tresc else None


def czekaj_na_panel(limit: float = 60) -> dict:
    koniec = time.monotonic() + limit
    while True:
        try:
            return api("GET", "/api/vault")
        except OSError as e:  # panel jeszcze nie słucha albo zerwał połączenie przy starcie
            if time.monotonic() > koniec:
                pytest.fail(f"panel {PANEL} nie odpowiada od {limit} s: {e}")
            time.sleep(1)


def polaczenie(token: str, pid: str) -> dict | None:
    return api("GET", "/api/state", token=token)["connections"].get(pid)


def log_polaczenia(stan: dict | None) -> str:
    if not stan:
        return "(panel nie zna tego połączenia)"
    return (f"stan {stan['state']}, szczegóły: {stan['detail'] or '-'}\n"
            + "\n".join(stan["log"]))


def czekaj_na_stan(token: str, pid: str, cel: str, limit: float) -> dict:
    """Czeka, aż połączenie dojdzie do stanu `cel`. Stan końcowy inny niż cel kończy test od razu."""
    koniec = time.monotonic() + limit
    while True:
        stan = polaczenie(token, pid)
        if stan and stan["state"] == cel:
            return stan
        if stan and stan["state"] not in AKTYWNE:
            pytest.fail(f"połączenie skończyło w stanie {stan['state']} zamiast {cel}:\n"
                        + log_polaczenia(stan))
        if time.monotonic() > koniec:
            pytest.fail(f"połączenie nie doszło do stanu {cel} w {limit} s:\n"
                        + log_polaczenia(stan))
        time.sleep(1)


def czekaj_na_koniec(token: str, pid: str) -> dict | None:
    """Czeka, aż połączenie przestanie być aktywne, i zwraca jego stan końcowy."""
    koniec = time.monotonic() + LIMIT_ROZLACZENIA
    while (stan := polaczenie(token, pid)) and stan["state"] in AKTYWNE:
        if time.monotonic() > koniec:
            pytest.fail(f"połączenie wciąż aktywne {LIMIT_ROZLACZENIA} s po rozłączeniu:\n"
                        + log_polaczenia(stan))
        time.sleep(1)
    return stan


def rozlacz_i_usun(token: str, pid: str):
    api("POST", f"/api/profiles/{pid}/disconnect", token=token)
    czekaj_na_koniec(token, pid)
    api("DELETE", f"/api/profiles/{pid}", token=token)


def rozmowa_przez_przekierowanie() -> tuple[str, str]:
    """Powitanie serwera i echo wiadomości przez przekierowany port.

    Pierwsze próby mogą trafić na puste połączenie: Docker przyjmuje je na porcie hosta,
    zanim socat w kontenerze dojdzie do serwera. Wtedy kolejna próba po sekundzie.
    """
    koniec = time.monotonic() + LIMIT_ROZMOWY
    while True:
        try:
            with socket.create_connection(PRZEKIEROWANIE, timeout=10) as gniazdo:
                plik = gniazdo.makefile("rwb")
                powitanie = plik.readline().decode().strip()
                if not powitanie:
                    raise ConnectionError("połączenie zamknięte bez powitania serwera")
                plik.write(WIADOMOSC.encode() + b"\n")
                plik.flush()
                return powitanie, plik.readline().decode().strip()
        except OSError as e:
            if time.monotonic() > koniec:
                raise AssertionError(
                    f"brak rozmowy z serwerem przez {PRZEKIEROWANIE[0]}:{PRZEKIEROWANIE[1]} "
                    f"w {LIMIT_ROZMOWY} s: {e}") from e
            time.sleep(1)


@pytest.fixture
def token():
    """Sesja panelu. Sejf zostaje w kontenerze, więc kolejny przebieg na tych samych
    kontenerach go otwiera i sprząta profil zostawiony przez przerwany przebieg."""
    if not PANEL:
        pytest.skip("test tunelu wymaga kontenerów z tests/ipsec/compose.yml "
                    "i zmiennej TUNNELBOX_IPSEC_PANEL")
    if czekaj_na_panel()["exists"]:
        token = api("POST", "/api/vault/unlock", {"password": HASLO_SEJFU})["token"]
    else:
        token = api("POST", "/api/vault/create", {"password": HASLO_SEJFU})["token"]
    for profil in api("GET", "/api/state", token=token)["profiles"]:
        if profil["name"] == NAZWA_PROFILU:
            rozlacz_i_usun(token, profil["id"])
    return token


@pytest.fixture
def profil(token):
    """Profil IPsec z jednym przekierowaniem do serwera za bramą. Po teście rozłączony i usunięty."""
    pid = api("POST", "/api/profiles", {
        "name": NAZWA_PROFILU,
        "vpn_type": "ipsec",
        "host": BRAMA,
        "ipsec_auth": "ikev2-psk",
        "ipsec_psk": PSK,
        "ipsec_local_id": ID_KLIENTA,
        "ipsec_remote_id": ID_BRAMY,
        "ipsec_remote_ts": SIEC_ZA_BRAMA,
        "forwards": [{"label": "serwer za bramą", "ip": SERWER,
                      "remote_port": PORT_SERWERA, "local_port": PORT_LOKALNY}],
    }, token=token)["id"]
    yield pid
    rozlacz_i_usun(token, pid)


def test_tunel_ipsec_przez_brame_strongswan(token, profil):
    api("POST", f"/api/profiles/{profil}/connect", {}, token=token)
    stan = czekaj_na_stan(token, profil, "connected", LIMIT_POLACZENIA)
    assert stan["forwards"] == [{"local_port": PORT_LOKALNY, "alive": True}], \
        log_polaczenia(stan)

    try:
        powitanie, echo = rozmowa_przez_przekierowanie()
    except AssertionError as e:
        pytest.fail(f"{e}\n" + log_polaczenia(polaczenie(token, profil)))
    nadawca = powitanie.removeprefix("tunnelbox-ipsec ")
    assert powitanie.startswith("tunnelbox-ipsec ") and nadawca, powitanie
    # serwer widzi adres wirtualny, który brama dała klientowi z puli: ruch szedł tunelem
    assert ipaddress.ip_address(nadawca) in PULA, (
        f"serwer widzi nadawcę {nadawca} spoza puli {PULA}:\n"
        + log_polaczenia(polaczenie(token, profil)))
    assert echo == WIADOMOSC

    # rozłączenie na żądanie kończy się czysto, bez błędu tunelu
    api("POST", f"/api/profiles/{profil}/disconnect", token=token)
    stan = czekaj_na_koniec(token, profil)
    assert stan and stan["state"] == "disconnected", log_polaczenia(stan)


def test_konfiguracja_bramy_zgodna_z_testem():
    """Adresy, identyfikatory i klucz w plikach bramy i compose.yml są tymi z testu, a job
    w ci.yml uruchamia test z adresem panelu z compose.yml na obrazie pod nazwą z compose.yml.
    Bez kontenerów: rozjazd po zmianie jednego pliku wychodzi już w zwykłym przebiegu pytest,
    a nie dopiero jako pominięty po cichu test tunelu w CI."""
    swanctl = (KATALOG / "brama" / "swanctl.conf").read_text(encoding="utf-8")
    assert f"local_ts = {SIEC_ZA_BRAMA}\n" in swanctl
    assert f"addrs = {PULA}\n" in swanctl
    assert f'secret = "{PSK}"\n' in swanctl
    assert re.search(rf"local \{{\n\s+auth = psk\n\s+id = {re.escape(ID_BRAMY)}\n", swanctl)
    assert re.search(rf"remote \{{\n\s+auth = psk\n\s+id = {re.escape(ID_KLIENTA)}\n", swanctl)

    serwer = (KATALOG / "brama" / "serwer.sh").read_text(encoding="utf-8")
    assert f"ip route replace {PULA} via 10.231.2.2\n" in serwer
    assert f"TCP-LISTEN:{PORT_SERWERA}," in serwer

    compose = (KATALOG / "compose.yml").read_text(encoding="utf-8")
    for adres in (BRAMA, "10.231.2.2", SERWER):
        assert f"ipv4_address: {adres}\n" in compose, adres
    assert ipaddress.ip_address(SERWER) in ipaddress.ip_network(SIEC_ZA_BRAMA)
    assert f'"{PRZEKIEROWANIE[0]}:{PRZEKIEROWANIE[1]}:{PORT_LOKALNY}"' in compose
    assert '"127.0.0.1:25270:8080"' in compose

    ci = (KATALOG.parent.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "TUNNELBOX_IPSEC_PANEL: http://127.0.0.1:25270\n" in ci
    obraz = re.search(r"^  tunnelbox:\n(?:    #.*\n)*    image: (\S+)\n", compose, re.M)
    assert obraz and f"tags: {obraz.group(1)}\n" in ci
