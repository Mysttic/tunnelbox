"""Testy menedżera połączeń.

Pierwsza część sprawdza logikę niezależną od sieci (tryby tokena, generowanie
configu). Druga przechodzi cały cykl życia tunelu SSL-VPN i IPsec z podstawionymi
procesami, bez Dockera i bez uprawnień roota.
"""

import io
import itertools
import os
import pathlib
import queue
import re
import subprocess
import sys
import threading
import time
import types

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "app"))

import connections  # noqa: E402
import ipsec  # noqa: E402
from conftest import sample_profile  # noqa: E402
from connections import (  # noqa: E402
    LOCAL_PORT_MAX,
    LOCAL_PORT_MIN,
    OTP_PROMPT_RE,
    Connection,
    ConnectionError_,
    ConnectionManager,
    local_host,
    token_mode,
)
from i18n import t  # noqa: E402


def test_local_host_unikalny_dla_kazdego_portu():
    # Każdy port lokalny musi mieć własny adres — Windows zapisuje poświadczenia
    # RDP pod kluczem TERMSRV/<adres> bez portu, więc wspólny adres oznaczałby
    # nadpisywanie haseł między maszynami.
    ports = range(LOCAL_PORT_MIN, LOCAL_PORT_MAX + 1)
    hosts = [local_host(p) for p in ports]
    assert len(set(hosts)) == len(hosts)


def test_local_host_zakres_i_przypisanie():
    assert local_host(LOCAL_PORT_MIN) == "127.0.0.2"
    assert local_host(LOCAL_PORT_MIN + 1) == "127.0.0.3"
    assert local_host(LOCAL_PORT_MAX) == "127.0.0.60"
    # musi zostać w pętli zwrotnej i nie kolidować z 127.0.0.1 ani adresem rozgłoszeniowym
    for p in range(LOCAL_PORT_MIN, LOCAL_PORT_MAX + 1):
        last = int(local_host(p).rsplit(".", 1)[1])
        assert 2 <= last <= 254


def test_token_mode_explicit():
    assert token_mode({"token_mode": "none"}) == "none"
    assert token_mode({"token_mode": "code"}) == "code"
    assert token_mode({"token_mode": "push"}) == "push"
    assert token_mode({"token_mode": "email"}) == "email"


def test_token_mode_legacy():
    # stary format profilu bez token_mode
    assert token_mode({"requires_token": True}) == "code"
    assert token_mode({"requires_token": False}) == "none"
    assert token_mode({}) == "none"


def _write(tmp_path, profile, otp=None):
    path = tmp_path / "vpn.conf"
    ConnectionManager._write_vpn_config(str(path), profile, otp)
    return path.read_text()


def test_config_code_with_otp(tmp_path):
    cfg = _write(tmp_path, {"host": "h", "username": "u", "password": "p",
                            "token_mode": "code"}, otp="123456")
    assert "no-ftm-push = 1" in cfg
    assert "otp = 123456" in cfg


def test_config_push_has_no_ftm_disable(tmp_path):
    # push: NIE wolno wyłączać ftm-push ani podawać otp
    cfg = _write(tmp_path, {"host": "h", "username": "u", "password": "p",
                            "token_mode": "push"}, otp=None)
    assert "no-ftm-push" not in cfg
    assert "otp" not in cfg


def test_config_email_bez_kodu_i_bez_push(tmp_path):
    # #52: kod przyjdzie dopiero po wysłaniu hasła — openfortivpn ma o niego zapytać,
    # a nie wysłać kod podany z góry ani czekać na push
    cfg = _write(tmp_path, {"host": "h", "username": "u", "password": "p",
                            "token_mode": "email"}, otp="123456")
    assert "no-ftm-push = 1" in cfg
    assert "otp" not in cfg


def test_config_none(tmp_path):
    cfg = _write(tmp_path, {"host": "h", "username": "u", "password": "p",
                            "token_mode": "none"})
    assert "no-ftm-push" not in cfg
    assert "otp" not in cfg


def test_add_forward_live_starts_forward():
    """Dokładanie maszyny do połączonego tunelu uruchamia nowe przekierowanie."""
    from connections import Connection
    mgr = ConnectionManager()
    conn = Connection("p1", 1)
    conn.state = "connected"
    mgr._connections["p1"] = conn
    started = []
    mgr._start_forward = lambda c, f: started.append((c.ns, f["local_port"]))

    mgr.add_forward_live("p1", {"ip": "10.0.0.5", "remote_port": 22, "local_port": 13399})
    assert started == [("vpn1", 13399)]


def test_add_forward_live_requires_connected():
    from connections import Connection, ConnectionError_
    import pytest as _pytest
    mgr = ConnectionManager()
    conn = Connection("p1", 1)
    conn.state = "connecting"          # jeszcze nie połączone
    mgr._connections["p1"] = conn
    with _pytest.raises(ConnectionError_):
        mgr.add_forward_live("p1", {"ip": "10.0.0.5", "remote_port": 22, "local_port": 13399})
    with _pytest.raises(ConnectionError_):
        mgr.add_forward_live("nieznane", {"ip": "10.0.0.5", "remote_port": 22, "local_port": 13399})


def test_add_forward_live_rejects_duplicate_port():
    from connections import Connection, ConnectionError_
    import pytest as _pytest
    mgr = ConnectionManager()
    conn = Connection("p1", 1)
    conn.state = "connected"
    conn.forwards.append({"local_port": 13399, "procs": []})
    mgr._connections["p1"] = conn
    with _pytest.raises(ConnectionError_):
        mgr.add_forward_live("p1", {"ip": "10.0.0.5", "remote_port": 22, "local_port": 13399})


def test_config_realm(tmp_path):
    cfg = _write(tmp_path, {"host": "vpn.klient.pl", "username": "u", "password": "p",
                            "realm": "myrealm"})
    assert "realm = myrealm" in cfg


def test_config_no_realm_when_empty(tmp_path):
    cfg = _write(tmp_path, {"host": "h", "username": "u", "password": "p", "realm": ""})
    assert "realm" not in cfg


def test_config_basic_fields_and_certs(tmp_path):
    cfg = _write(tmp_path, {"host": "10.0.0.1", "port": 10443, "username": "u",
                            "password": "sekret", "trusted_certs": ["aa11", "bb22"]})
    assert "host = 10.0.0.1" in cfg
    assert "port = 10443" in cfg
    assert "set-dns = 0" in cfg
    assert "trusted-cert = aa11" in cfg
    assert "trusted-cert = bb22" in cfg


@pytest.mark.skipif(sys.platform == "win32", reason="uprawnienia POSIX (0600) — sprawdzane na Linuksie/CI")
def test_config_file_permissions(tmp_path):
    import os
    path = tmp_path / "vpn.conf"
    ConnectionManager._write_vpn_config(str(path), {"host": "h", "username": "u",
                                                    "password": "p"}, None)
    mode = os.stat(path).st_mode & 0o777
    assert mode == 0o600


def test_vpn_type_domyslnie_ssl():
    from connections import vpn_type
    # profile zapisane przed wprowadzeniem IPsec nie mają tego pola
    assert vpn_type({}) == "ssl"
    assert vpn_type({"vpn_type": "ssl"}) == "ssl"
    assert vpn_type({"vpn_type": "cokolwiek"}) == "ssl"
    assert vpn_type({"vpn_type": "ipsec"}) == "ipsec"


# ---------------------------------------------------------------------------
# Cykl życia połączenia z podstawionymi procesami
#
# Prawdziwy tunel potrzebuje roota, przestrzeni sieciowych, openfortivpn albo
# charona i socata. Tu zamiast nich działają atrapy: moduł `subprocess` widziany
# przez connections zastępuje AtrapaSystemu, która zapisuje polecenia i zwraca
# atrapy procesów. Wyjście klienta VPN test wpisuje sam, linia po linii, a cykl
# życia biegnie w prawdziwych wątkach menedżera, tak jak w kontenerze.
# ---------------------------------------------------------------------------

LIMIT = 5.0  # górny limit czekania na zdarzenie; w praktyce wszystko trwa milisekundy
SIGTERM, SIGKILL = 15, 9  # numery z Linuksa: na Windowsie moduł signal nie ma SIGKILL

# PID-y atrap leżą poza zakresem Linuksa (najwyżej 4194304), więc nawet sygnał
# wysłany przez pomyłkę prawdziwym os.killpg nie trafi w żaden proces
_PID_ATRAP = itertools.count(10_000_001)

RDP = {"label": "RDP", "ip": "10.10.10.11", "remote_port": 3389, "local_port": 13391}

# openfortivpn od połączenia z bramą do zestawienia tunelu
TUNEL_WSTAL = (
    "INFO:   Connected to gateway.",
    "INFO:   Authenticated.",
    "INFO:   Remote gateway has allocated a VPN.",
    "INFO:   Interface ppp0 is UP.",
    "INFO:   Tunnel is up and running.",
)

# sprzątanie po połączeniu z indeksem 1 (netns vpn1, podsieć 203.0.113.4/30)
SPRZATANIE_VPN1 = [
    ["iptables", "-t", "nat", "-D", "POSTROUTING", "-s", "203.0.113.4/30", "-j", "MASQUERADE"],
    ["ip", "netns", "del", "vpn1"],
    ["ip", "link", "del", "veth1r"],
]


def nazwa_programu(cmd):
    """Program uruchamiany poleceniem, bez opakowań `ip netns exec <ns>` i `stdbuf`."""
    cmd = list(cmd)
    if cmd[:3] == ["ip", "netns", "exec"]:
        cmd = cmd[4:]
    if cmd and cmd[0] == "stdbuf":
        cmd = cmd[1:]
        while cmd and cmd[0].startswith("-"):
            cmd = cmd[1:]
    return cmd[0].rsplit("/", 1)[-1]


def wynik(kod=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], kod, stdout, stderr)


def czekaj_az(warunek, opis):
    koniec = time.monotonic() + LIMIT
    while not warunek():
        if time.monotonic() > koniec:
            raise AssertionError(f"nie doczekano się: {opis}")
        time.sleep(0.005)


class Strumien:
    """Potok wyjścia atrapy: test dopisuje linie, menedżer czyta je jak z prawdziwego potoku."""

    _KONIEC = object()

    def __init__(self):
        self._kolejka = queue.Queue()
        self._reszta = ""

    def wpisz(self, *linie):
        for linia in linie:
            self._kolejka.put(linia + "\n")

    def zamknij(self):
        self._kolejka.put(self._KONIEC)

    def __iter__(self):
        return self

    def __next__(self):
        linia = self._kolejka.get()
        if linia is self._KONIEC:
            self._kolejka.put(self._KONIEC)  # kolejny czytelnik też ma zobaczyć koniec
            raise StopIteration
        return linia

    def read(self, n=-1):
        """Po znaku, jak strumień tekstowy z Popen — menedżer czyta wyjście klienta
        po jednym znaku, żeby zobaczyć pytanie o kod bez końca linii (#52)."""
        assert n == 1
        if not self._reszta:
            try:
                self._reszta = next(self)
            except StopIteration:
                return ""
        znak, self._reszta = self._reszta[0], self._reszta[1:]
        return znak


class AtrapaProcesu:
    """Udaje subprocess.Popen: pid, potoki wyjścia, poll/wait i reakcja na sygnały."""

    def __init__(self, args, kwargs):
        self.args = list(args)
        self.kwargs = kwargs
        self.program = nazwa_programu(args)
        self.pid = next(_PID_ATRAP)
        self.stdout = Strumien()
        self.stderr = Strumien()
        self.stdin = io.StringIO() if kwargs.get("stdin") == subprocess.PIPE else None
        self.returncode = None
        self.sygnaly = []               # odebrane sygnały, w kolejności
        self.ignoruje_sigterm = False   # jak proces, który nie reaguje na prośbę o koniec
        self._koniec = threading.Event()
        self._blokada = threading.Lock()

    def zakoncz(self, kod=0):
        """Proces kończy pracę z podanym kodem i zamyka swoje potoki."""
        with self._blokada:
            if self.returncode is not None:
                return
            self.returncode = kod
        self.stdout.zamknij()
        self.stderr.zamknij()
        self._koniec.set()

    def sygnal(self, sig):
        if self.returncode is not None:
            return  # jak Popen: do zakończonego procesu sygnał już nie trafia
        self.sygnaly.append(sig)
        if not (sig == SIGTERM and self.ignoruje_sigterm):
            self.zakoncz(-sig)

    # interfejs subprocess.Popen

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if timeout is None:
            self._koniec.wait()
        elif not self._koniec.wait(min(timeout, 0.2)):
            # kod daje procesowi do 5 s, a atrapa kończy się od razu po sygnale,
            # więc dłuższe czekanie niczego by nie zmieniło, tylko wydłużyło test
            raise subprocess.TimeoutExpired(self.args, timeout)
        return self.returncode

    def terminate(self):
        self.sygnal(SIGTERM)

    def kill(self):
        self.sygnal(SIGKILL)


class AtrapaSystemu:
    """Zastępuje moduł subprocess w connections: zapisuje polecenia, zwraca atrapy procesów."""

    DEVNULL = subprocess.DEVNULL
    PIPE = subprocess.PIPE
    STDOUT = subprocess.STDOUT
    TimeoutExpired = subprocess.TimeoutExpired

    def __init__(self):
        self.polecenia = []  # polecenia subprocess.run, w kolejności
        self.procesy = []    # atrapy z subprocess.Popen, w kolejności
        self._reguly = []
        self._przy_starcie = {}
        self._zmiana = threading.Condition()

    def regula(self, wzorzec, kod=0, stdout="", stderr="", brak=False, akcja=None):
        """Odpowiedź na polecenie, w którym (po złączeniu spacjami) występuje wyrażenie
        `wzorzec`. `brak` udaje brak programu, a `akcja` wykonuje się przed odpowiedzią.
        Wygrywa pierwsza pasująca reguła; pozostałe polecenia kończą się sukcesem."""
        self._reguly.append((re.compile(wzorzec), wynik(kod, stdout, stderr), brak, akcja))

    def przy_starcie(self, program, zachowanie):
        """`zachowanie(proces)` wykona się jeszcze wewnątrz Popen, a więc czasem pod
        blokadą menedżera: może pisać do potoków i kończyć proces, ale nie woła menedżera."""
        self._przy_starcie[program] = zachowanie

    def uruchomione(self, program):
        with self._zmiana:
            return [p for p in self.procesy if p.program == program]

    def czekaj_na_proces(self, program, ktory=1):
        """Zwraca `ktory` z kolei proces programu, czekając, aż menedżer go uruchomi."""
        koniec = time.monotonic() + LIMIT
        with self._zmiana:
            while True:
                pasujace = [p for p in self.procesy if p.program == program]
                if len(pasujace) >= ktory:
                    return pasujace[ktory - 1]
                zostalo = koniec - time.monotonic()
                if zostalo <= 0:
                    raise AssertionError(f"menedżer nie uruchomił {program} (#{ktory})")
                self._zmiana.wait(zostalo)

    def proces_o_pid(self, pid):
        with self._zmiana:
            return next((p for p in self.procesy if p.pid == pid), None)

    def zakoncz_wszystkie(self):
        with self._zmiana:
            procesy = list(self.procesy)
        for proc in procesy:
            proc.zakoncz(-SIGKILL)

    # interfejs modułu subprocess

    def run(self, cmd, **kwargs):
        self.polecenia.append(list(cmd))
        tekst = " ".join(cmd)
        for wzorzec, odpowiedz, brak, akcja in self._reguly:
            if wzorzec.search(tekst):
                if akcja:
                    akcja()
                if brak:
                    raise FileNotFoundError(2, "No such file or directory", cmd[0])
                return odpowiedz
        return wynik()

    def Popen(self, cmd, **kwargs):
        proc = AtrapaProcesu(cmd, kwargs)
        with self._zmiana:
            self.procesy.append(proc)
            self._zmiana.notify_all()
        zachowanie = self._przy_starcie.get(proc.program)
        if zachowanie:
            zachowanie(proc)
        return proc


class OsZAtrapami:
    """Moduł os widziany przez connections: prawdziwy, poza sygnałami dla grup procesów."""

    def __init__(self, system):
        self._system = system

    def __getattr__(self, nazwa):
        return getattr(os, nazwa)

    def _zywy(self, pid):
        proc = self._system.proces_o_pid(pid)
        if proc is None or proc.returncode is not None:
            raise ProcessLookupError(pid)
        return proc

    def getpgid(self, pid):
        self._zywy(pid)
        return pid  # start_new_session=True: proces jest liderem własnej grupy

    def killpg(self, pgid, sig):
        self._zywy(pgid).sygnal(sig)


class AtrapaSterowaniaIpsec:
    """Zastępuje sterowanie demonem charon: XFRM w jądrze, gniazdo vici i swanctl."""

    def __init__(self):
        self.xfrm = True
        self.wczytanie = wynik(0, "loaded connection 'fvpn'\n")
        self.zestawienie = wynik(
            0, "[IKE] establishing CHILD_SA fvpn{1}\ninitiate completed successfully\n")
        self.zainstalowany = [True]  # kolejne odpowiedzi --list-sas, ostatnia się powtarza
        self.przed_zestawieniem = None
        self.wywolania = []
        self._blokada = threading.Lock()

    def xfrm_available(self, ns=None):
        return self.xfrm

    def wait_for_vici(self, cfg_dir, alive=None, timeout=None):
        # gniazdo sterujące istnieje, dopóki demon żyje
        return alive is None or alive()

    def swanctl(self, cfg_dir, args, timeout=30):
        with self._blokada:
            self.wywolania.append(list(args))
        if args[0] == "--load-all":
            return self.wczytanie
        if args[0] == "--initiate":
            if self.przed_zestawieniem:
                self.przed_zestawieniem()
            if isinstance(self.zestawienie, BaseException):
                raise self.zestawienie
            return self.zestawienie
        if args[0] == "--list-sas":
            with self._blokada:
                stoi = (self.zainstalowany.pop(0) if len(self.zainstalowany) > 1
                        else self.zainstalowany[0])
            return wynik(0, "fvpn: #1, reqid 1, INSTALLED, TUNNEL\n" if stoi else "")
        raise AssertionError(f"nieoczekiwane polecenie swanctl: {args}")


@pytest.fixture
def system(monkeypatch, tmp_path):
    """Podstawia procesy, sygnały, czas i katalogi systemowe pod menedżerem połączeń."""
    watki_przed = set(threading.enumerate())
    atrapa = AtrapaSystemu()
    monkeypatch.setattr(connections, "subprocess", atrapa)
    monkeypatch.setattr(connections, "os", OsZAtrapami(atrapa))
    monkeypatch.setattr(connections, "signal",
                        types.SimpleNamespace(SIGTERM=SIGTERM, SIGKILL=SIGKILL))
    # kod czeka 0,3 s na start socata i co WATCH_INTERVAL sprawdza tunel IPsec;
    # atrapy reagują od razu, więc wystarczy chwila
    monkeypatch.setattr(connections, "time",
                        types.SimpleNamespace(sleep=lambda s: time.sleep(min(s, 0.01))))
    monkeypatch.setattr(connections, "KILL_GRACE_SECONDS", 0.05)
    monkeypatch.setattr(connections, "NETNS_ETC_DIR", str(tmp_path / "netns"))
    monkeypatch.setattr(connections, "SSL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(ipsec, "RUNTIME_ROOT", str(tmp_path / "ipsec"))
    yield atrapa
    # nic nie może przeżyć testu: kończymy atrapy i czekamy na wątki menedżera
    atrapa.zakoncz_wszystkie()
    for watek in set(threading.enumerate()) - watki_przed:
        watek.join(timeout=LIMIT)
        assert not watek.is_alive(), f"po teście został wątek {watek.name}"


@pytest.fixture
def mgr(system):
    menedzer = ConnectionManager()
    yield menedzer
    menedzer.disconnect_all()


@pytest.fixture
def sterowanie(monkeypatch):
    atrapa = AtrapaSterowaniaIpsec()
    monkeypatch.setattr(ipsec, "xfrm_available", atrapa.xfrm_available)
    monkeypatch.setattr(ipsec, "wait_for_vici", atrapa.wait_for_vici)
    monkeypatch.setattr(ipsec, "swanctl", atrapa.swanctl)
    return atrapa


def profil_ssl(**zmiany):
    return sample_profile(**{"id": "p1", "forwards": [dict(RDP)], **zmiany})


def profil_ipsec(**zmiany):
    return profil_ssl(**{"vpn_type": "ipsec", "ipsec_auth": "ikev1-psk-xauth",
                         "ipsec_psk": "klucz-wspolny-psk", **zmiany})


def czekaj_na_stan(mgr, pid, stan):
    """Czeka, aż połączenie dojdzie do stanu `stan`, i zwraca jego status."""
    czekaj_az(lambda: mgr.status().get(pid, {}).get("state") == stan, f"{pid} w stanie {stan}")
    return mgr.status()[pid]


def zestaw_tunel_ssl(system, mgr, profil=None, ktory=1):
    """Łączy profil SSL-VPN i doprowadza go do stanu połączonego. Zwraca atrapę openfortivpn."""
    profil = profil or profil_ssl()
    mgr.connect(profil, None)
    vpn = system.czekaj_na_proces("openfortivpn", ktory)
    vpn.stdout.wpisz(*TUNEL_WSTAL)
    czekaj_na_stan(mgr, profil["id"], "connected")
    return vpn


def zajety_port(proc):
    """Zewnętrzny socat (w głównym netns) pada od razu, bo port jest zajęty."""
    if proc.args[0] == "socat":
        proc.stderr.wpisz("socat[42] E bind(5, {AF=2 0.0.0.0:13391}, 16): Address already in use")
        proc.zakoncz(1)


# --- przygotowanie kontenera ---

def test_menedzer_przygotowuje_routing_kontenera(system):
    ConnectionManager()
    assert system.polecenia == [
        ["sysctl", "-w", "net.ipv4.ip_forward=1"],
        ["sysctl", "-w", "net.ipv4.conf.all.rp_filter=0"],
        ["sysctl", "-w", "net.ipv4.conf.default.rp_filter=0"],
    ]


def test_brak_sysctl_nie_blokuje_startu_menedzera(system):
    system.regula(r"^sysctl ", brak=True)
    ConnectionManager()
    assert len(system.polecenia) == 3


# --- SSL-VPN: ścieżki szczęśliwe ---

def test_ssl_zestawia_tunel_z_przekierowaniem_i_sprzata_po_rozlaczeniu(system, mgr, tmp_path):
    system.regula(r"ip route$", stdout="default dev ppp0 scope link\n")
    system.regula(r"ip route get 10\.10\.10\.11$",
                  stdout="10.10.10.11 dev ppp0 src 10.212.134.200 uid 0\n    cache\n")
    mgr.connect(profil_ssl(), None)

    vpn = system.czekaj_na_proces("openfortivpn")
    cfg = vpn.args[-1]
    assert vpn.args == ["ip", "netns", "exec", "vpn1", "stdbuf", "-oL", "-eL",
                        "openfortivpn", "-c", cfg]
    assert "host = vpn.klient.pl" in pathlib.Path(cfg).read_text()
    assert mgr.status()["p1"]["state"] == "connecting"
    assert mgr.is_active("p1")

    vpn.stdout.wpisz(*TUNEL_WSTAL)
    stan = czekaj_na_stan(mgr, "p1", "connected")
    assert stan["detail"] == ""
    assert stan["forwards"] == [{"local_port": 13391, "alive": True}]
    assert t("conn.route", line="default dev ppp0 scope link") in stan["log"]
    assert t("conn.routeTo", ip="10.10.10.11",
             line="10.10.10.11 dev ppp0 src 10.212.134.200 uid 0") in stan["log"]
    assert "Przekierowanie: 127.0.0.2:13391 -> 10.10.10.11:3389 (RDP)" in stan["log"]

    # własna przestrzeń sieciowa z podsiecią transferową 203.0.113.4/30
    for polecenie in (
        ["ip", "netns", "add", "vpn1"],
        ["ip", "link", "add", "veth1r", "type", "veth", "peer", "name", "veth1n"],
        ["ip", "link", "set", "veth1n", "netns", "vpn1"],
        ["ip", "addr", "add", "203.0.113.5/30", "dev", "veth1r"],
        ["ip", "netns", "exec", "vpn1", "ip", "addr", "add", "203.0.113.6/30", "dev", "veth1n"],
        ["ip", "netns", "exec", "vpn1", "ip", "route", "add", "default", "via", "203.0.113.5"],
        ["iptables", "-t", "nat", "-A", "POSTROUTING", "-s", "203.0.113.4/30", "-j", "MASQUERADE"],
    ):
        assert polecenie in system.polecenia
    resolv = tmp_path / "netns" / "vpn1" / "resolv.conf"
    assert resolv.read_text() == "nameserver 1.1.1.1\nnameserver 8.8.8.8\n"

    # para socat: w netns do maszyny klienta, w głównym netns do końca veth
    wewnetrzny, zewnetrzny = system.uruchomione("socat")
    assert wewnetrzny.args == ["ip", "netns", "exec", "vpn1", "socat",
                               "TCP-LISTEN:13391,fork,reuseaddr", "TCP:10.10.10.11:3389"]
    assert zewnetrzny.args == ["socat", "TCP-LISTEN:13391,fork,reuseaddr",
                               "TCP:203.0.113.6:13391"]
    # każdy proces we własnej grupie, inaczej killpg trafiłby w sam panel
    assert all(p.kwargs.get("start_new_session") is True for p in system.procesy)

    mgr.disconnect("p1")
    stan = czekaj_na_stan(mgr, "p1", "disconnected")
    assert stan["detail"] == ""
    assert stan["forwards"] == []
    assert vpn.sygnaly == [SIGTERM]
    assert wewnetrzny.sygnaly == [SIGTERM]
    assert zewnetrzny.sygnaly == [SIGTERM]
    assert system.polecenia[-3:] == SPRZATANIE_VPN1
    assert not resolv.parent.exists()
    assert not pathlib.Path(cfg).exists()
    assert not mgr.is_active("p1")


def test_ssl_odrzucony_kod_otp_nie_zostaje_na_dysku(system, mgr):
    mgr.connect(profil_ssl(token_mode="code"), "123456")
    vpn = system.czekaj_na_proces("openfortivpn")
    cfg = pathlib.Path(vpn.args[-1])
    tresc = cfg.read_text()
    assert "no-ftm-push = 1" in tresc  # kod wpisany ręcznie zamiast powiadomienia push
    assert "otp = 123456" in tresc

    vpn.stdout.wpisz("ERROR:  Could not authenticate to gateway. Please check the password, "
                     "client certificate, etc.")
    vpn.zakoncz(1)
    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t("conn.authRejected")
    assert not cfg.exists()  # hasło i kod nie zostają na dysku


def test_dolozenie_przekierowania_do_dzialajacego_tunelu(system, mgr):
    zestaw_tunel_ssl(system, mgr)
    mgr.add_forward_live("p1", {"ip": "10.10.10.12", "remote_port": 22, "local_port": 13392})
    stan = mgr.status()["p1"]
    assert stan["forwards"] == [{"local_port": 13391, "alive": True},
                                {"local_port": 13392, "alive": True}]
    # bez etykiety przekierowanie podpisuje się adresem maszyny
    assert "Przekierowanie: 127.0.0.3:13392 -> 10.10.10.12:22 (10.10.10.12)" in stan["log"]


def test_diagnostyka_pokazuje_blad_trasy_do_maszyny(system, mgr):
    system.regula(r"ip route get 10\.10\.10\.11$", kod=2,
                  stderr="RTNETLINK answers: Network is unreachable\n")
    zestaw_tunel_ssl(system, mgr)
    log = mgr.status()["p1"]["log"]
    assert t("conn.routeTo", ip="10.10.10.11",
             line="RTNETLINK answers: Network is unreachable") in log
    assert log.index(t("conn.diagStart")) < log.index(t("conn.diagEnd"))


def test_status_pokazuje_ostatnie_linie_logu_i_martwe_przekierowanie(system, mgr):
    vpn = zestaw_tunel_ssl(system, mgr)
    vpn.stdout.wpisz(*(f"DEBUG:  linia {i}" for i in range(100)))
    czekaj_az(lambda: "DEBUG:  linia 99" in mgr.status()["p1"]["log"], "koniec logu w statusie")

    stan = mgr.status()["p1"]
    assert len(stan["log"]) == 60
    assert stan["log"][-1] == "DEBUG:  linia 99"

    system.uruchomione("socat")[0].zakoncz(1)
    assert mgr.status()["p1"]["forwards"] == [{"local_port": 13391, "alive": False}]


# --- SSL-VPN: błędy ---

@pytest.mark.parametrize("linie, klucz", [
    (["ERROR:  Could not authenticate to gateway. Please check the password, client "
      "certificate, etc."], "conn.authRejected"),
    (["ERROR:  Could not connect to gateway (Connection timed out)."], "conn.unreachable"),
    (["ERROR:  Could not open /dev/ppp: No such file or directory"], "conn.noPpp"),
    (["ERROR:  Could not authenticate to gateway.", "ERROR:  Connection refused"],
     "conn.authRejected"),
    (["ERROR:  SSL_connect: unexpected eof while reading"], "conn.failed"),
], ids=["haslo", "brama", "ppp", "pierwsza-przyczyna", "nieznana"])
def test_ssl_klient_pada_przy_zestawianiu(system, mgr, linie, klucz):
    mgr.connect(profil_ssl(), None)
    vpn = system.czekaj_na_proces("openfortivpn")
    vpn.stdout.wpisz(*linie)
    vpn.zakoncz(1)

    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t(klucz)
    assert stan["log"] == linie
    assert stan["pending_cert"] is None
    assert not system.uruchomione("socat")
    assert system.polecenia[-3:] == SPRZATANIE_VPN1
    assert not mgr.is_active("p1")


def test_ssl_zerwanie_po_zestawieniu_to_zerwanie_a_nie_nieosiagalna_brama(system, mgr):
    vpn = zestaw_tunel_ssl(system, mgr)
    vpn.stdout.wpisz("ERROR:  read: Connection timed out", "INFO:   Cleanup, joining threads...")
    vpn.zakoncz(1)

    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t("conn.dropped")
    assert [p.sygnaly for p in system.uruchomione("socat")] == [[SIGTERM], [SIGTERM]]
    assert system.polecenia[-3:] == SPRZATANIE_VPN1


def test_ssl_nieznany_certyfikat_czeka_na_decyzje_uzytkownika(system, mgr):
    odcisk = "a1b2c3d4" * 8
    mgr.connect(profil_ssl(), None)
    vpn = system.czekaj_na_proces("openfortivpn")
    vpn.stdout.wpisz(
        "ERROR:  Gateway certificate validation failed, and the certificate digest is not "
        "in the local whitelist. If you trust it, rerun with:",
        f"ERROR:      --trusted-cert {odcisk}",
        "ERROR:  or add this line to your config file:",
        f"ERROR:      trusted-cert = {odcisk}",
        "INFO:   Closed connection to gateway.",
    )
    vpn.zakoncz(1)

    stan = czekaj_na_stan(mgr, "p1", "need_trust")
    assert stan["detail"] == t("conn.unknownCert")
    assert stan["pending_cert"] == odcisk
    assert not mgr.is_active("p1")

    assert mgr.take_pending_cert("p1") == odcisk
    stan = mgr.status()["p1"]
    assert stan["state"] == "disconnected"
    assert stan["pending_cert"] is None
    assert mgr.take_pending_cert("p1") is None  # odcisk wydawany jest tylko raz
    assert mgr.take_pending_cert("nieznany") is None


def test_ssl_nieudane_przekierowanie_przerywa_tunel(system, mgr):
    system.przy_starcie("socat", zajety_port)
    mgr.connect(profil_ssl(), None)
    vpn = system.czekaj_na_proces("openfortivpn")
    vpn.stdout.wpisz(*TUNEL_WSTAL)

    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t("conn.forwardsFailed",
                               error=t("conn.forwardFailed", port=13391, code=1))
    assert vpn.sygnaly == [SIGTERM]
    wewnetrzny = system.uruchomione("socat")[0]
    assert wewnetrzny.sygnaly == [SIGTERM]  # żywa połowa pary też jest gaszona
    czekaj_az(lambda: any("Address already in use" in linia and linia.startswith("socat[13391]")
                          for linia in mgr.status()["p1"]["log"]), "błąd socata w logu")


# --- przerwanie w trakcie zestawiania ---

def test_rozlaczenie_w_trakcie_budowy_netns(system, mgr):
    system.regula(r"^iptables -t nat -A", akcja=lambda: mgr.disconnect("p1"))
    mgr.connect(profil_ssl(), None)
    stan = czekaj_na_stan(mgr, "p1", "disconnected")
    assert stan["detail"] == ""
    assert not system.uruchomione("openfortivpn")
    assert system.polecenia[-3:] == SPRZATANIE_VPN1


def test_ssl_rozlaczenie_przed_startem_klienta(system, mgr, tmp_path):
    def zapisz_i_rozlacz(path, profile, otp):
        ConnectionManager._write_vpn_config(path, profile, otp)
        mgr.disconnect("p1")

    mgr._write_vpn_config = zapisz_i_rozlacz
    mgr.connect(profil_ssl(), None)
    czekaj_na_stan(mgr, "p1", "disconnected")
    assert not system.uruchomione("openfortivpn")
    assert not (tmp_path / "vpn_p1.conf").exists()


def test_klient_ignorujacy_sigterm_dostaje_sigkill_po_czasie_karencji(system, mgr, monkeypatch):
    monkeypatch.setattr(connections, "KILL_GRACE_SECONDS", 0.5)
    system.przy_starcie("openfortivpn", lambda p: setattr(p, "ignoruje_sigterm", True))
    vpn = zestaw_tunel_ssl(system, mgr)

    mgr.disconnect("p1")
    # do czasu SIGKILL połączenie jest w trakcie rozłączania i nadal zajmuje profil
    assert mgr.status()["p1"]["state"] == "disconnecting"
    assert mgr.is_active("p1")
    czekaj_na_stan(mgr, "p1", "disconnected")
    assert vpn.sygnaly == [SIGTERM, SIGKILL]


def test_sprzatanie_nie_wisi_na_procesie_ignorujacym_sigterm(system, mgr):
    system.przy_starcie("socat", lambda p: setattr(p, "ignoruje_sigterm", True))
    zestaw_tunel_ssl(system, mgr)
    mgr.disconnect("p1")
    czekaj_na_stan(mgr, "p1", "disconnected")
    assert [p.sygnaly for p in system.uruchomione("socat")] == [[SIGTERM], [SIGTERM]]


# --- błędy budowy przestrzeni sieciowej ---

def test_brak_narzedzia_ip(system, mgr):
    system.regula(r"^ip netns add", brak=True)
    mgr.connect(profil_ssl(), None)
    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t("conn.internal", error=t("conn.missingTool", tool="ip"))
    assert not system.uruchomione("openfortivpn")


def test_blad_polecenia_przy_budowie_netns_trafia_do_komunikatu(system, mgr):
    system.regula(r"^ip link add veth1r", kod=2, stderr="RTNETLINK answers: File exists\n")
    mgr.connect(profil_ssl(), None)
    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t(
        "conn.internal",
        error="ip link add veth1r type veth peer name veth1n: RTNETLINK answers: File exists")
    assert not system.uruchomione("openfortivpn")
    assert system.polecenia[-3:] == SPRZATANIE_VPN1


# --- API menedżera ---

def test_drugie_polaczenie_tego_samego_profilu_jest_odrzucane(system, mgr):
    zestaw_tunel_ssl(system, mgr)
    with pytest.raises(ConnectionError_) as blad:
        mgr.connect(profil_ssl(), None)
    assert blad.value.code == "already_active"
    assert str(blad.value) == t("conn.alreadyActive")


def test_po_bledzie_profil_mozna_polaczyc_ponownie_z_tym_samym_indeksem(system, mgr):
    mgr.connect(profil_ssl(), None)
    system.czekaj_na_proces("openfortivpn").zakoncz(1)
    czekaj_na_stan(mgr, "p1", "error")

    mgr.connect(profil_ssl(), None)
    drugi = system.czekaj_na_proces("openfortivpn", 2)
    assert drugi.args[3] == "vpn1"  # indeks zwolniony po błędzie wrócił do puli


def test_limit_jednoczesnych_polaczen(system, mgr):
    mgr._used_indexes.update(range(1, 63))  # wszystkie bloki /30 w 203.0.113.0/24 zajęte
    with pytest.raises(ConnectionError_) as blad:
        mgr.connect(profil_ssl(), None)
    assert str(blad.value) == t("conn.tooMany")
    assert mgr.status() == {}


def test_disconnect_all_rozlacza_wszystkie_tunele(system, mgr):
    vpn1 = zestaw_tunel_ssl(system, mgr, profil_ssl(id="p1"))
    vpn2 = zestaw_tunel_ssl(system, mgr, profil_ssl(id="p2", forwards=[dict(RDP, local_port=13392)]),
                            ktory=2)
    assert vpn2.args[3] == "vpn2"
    assert ["iptables", "-t", "nat", "-A", "POSTROUTING", "-s", "203.0.113.8/30",
            "-j", "MASQUERADE"] in system.polecenia

    mgr.disconnect_all()
    czekaj_na_stan(mgr, "p1", "disconnected")
    czekaj_na_stan(mgr, "p2", "disconnected")
    assert vpn1.sygnaly == [SIGTERM]
    assert vpn2.sygnaly == [SIGTERM]
    assert all(p.returncode is not None for p in system.uruchomione("socat"))
    assert not mgr.is_active("p1")
    assert not mgr.is_active("p2")


def test_rozlaczenie_nieaktywnego_polaczenia_nic_nie_zmienia(system, mgr):
    mgr.disconnect("nieznany")
    mgr.connect(profil_ssl(), None)
    system.czekaj_na_proces("openfortivpn").zakoncz(1)
    czekaj_na_stan(mgr, "p1", "error")

    mgr.disconnect("p1")
    assert mgr.status()["p1"]["state"] == "error"


def test_reset_kasuje_tylko_nieaktywny_wpis(system, mgr):
    vpn = zestaw_tunel_ssl(system, mgr)
    mgr.reset("p1")
    assert mgr.status()["p1"]["state"] == "connected"  # działającego tunelu reset nie rusza

    vpn.zakoncz(1)
    czekaj_na_stan(mgr, "p1", "error")
    mgr.reset("p1")
    assert "p1" not in mgr.status()
    mgr.reset("p1")  # brak wpisu: nic się nie dzieje


# --- IPsec ---

def test_ipsec_zestawia_tunel_i_kasuje_klucze_po_rozlaczeniu(system, sterowanie, mgr):
    system.regula(r"xfrm state count$", stdout="SAD count 2\n")
    mgr.connect(profil_ipsec(), None)
    stan = czekaj_na_stan(mgr, "p1", "connected")

    charon = system.czekaj_na_proces("charon-systemd")
    assert charon.args == ["ip", "netns", "exec", "vpn1", "stdbuf", "-oL", "-eL",
                           ipsec.CHARON_BIN]
    assert charon.kwargs.get("start_new_session") is True
    cfg_dir = ipsec.config_dir("vpn1")
    assert charon.kwargs["env"]["STRONGSWAN_CONF"] == f"{cfg_dir}/strongswan.conf"
    swanctl_conf = pathlib.Path(cfg_dir, "swanctl", "swanctl.conf")
    assert "klucz-wspolny-psk" in swanctl_conf.read_text(encoding="utf-8")

    assert [w[0] for w in sterowanie.wywolania[:2]] == ["--load-all", "--initiate"]
    assert t("conn.configLoaded") in stan["log"]
    assert "swanctl: initiate completed successfully" in stan["log"]
    assert "SA: SAD count 2" in stan["log"]
    assert stan["forwards"] == [{"local_port": 13391, "alive": True}]

    mgr.disconnect("p1")
    stan = czekaj_na_stan(mgr, "p1", "disconnected")
    assert stan["detail"] == ""
    assert charon.sygnaly == [SIGTERM]
    assert not os.path.exists(cfg_dir)  # hasło i klucz PSK nie zostają na dysku
    assert system.polecenia[-3:] == SPRZATANIE_VPN1


def test_ipsec_tunel_zestawiony_tuz_po_limicie_jest_polaczony(system, sterowanie, mgr):
    # swanctl zgłasza błąd, ale SA istnieje: liczy się faktyczny stan tunelu
    sterowanie.zestawienie = wynik(1, "", "initiate failed: establishing CHILD_SA 'fvpn' timed out\n")
    mgr.connect(profil_ipsec(), None)
    stan = czekaj_na_stan(mgr, "p1", "connected")
    assert stan["detail"] == ""
    assert "swanctl: initiate failed: establishing CHILD_SA 'fvpn' timed out" in stan["log"]


@pytest.mark.parametrize("wyjscie, klucz", [
    ("[IKE] sending retransmit 1 of request message ID 0, seq 1\n"
     "[IKE] sending retransmit 2 of request message ID 0, seq 1\n", "ipsec.gatewaySilent"),
    ("[IKE] establishing CHILD_SA fvpn{1}\n", "ipsec.timeout"),
], ids=["brama-milczy", "limit-czasu"])
def test_ipsec_tunel_ktory_nie_wstal(system, sterowanie, mgr, wyjscie, klucz):
    sterowanie.zestawienie = wynik(1, wyjscie, "initiate failed\n")
    sterowanie.zainstalowany = [False]
    mgr.connect(profil_ipsec(), None)
    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t(klucz)
    assert system.czekaj_na_proces("charon-systemd").sygnaly == [SIGTERM]
    assert not system.uruchomione("socat")


def test_ipsec_przyczyne_bledu_podaje_log_charona(system, sterowanie, mgr):
    szum = "00[LIB] plugin 'kernel-libipsec': failed to load - kernel_libipsec_plugin_create not found"
    odmowa = "12[IKE] XAuth authentication of 'jkowalski' (myself) failed"
    system.przy_starcie("charon-systemd", lambda p: p.stdout.wpisz(szum, odmowa))
    # swanctl kończy się dopiero, gdy wątek logu przetłumaczy przyczynę
    sterowanie.przed_zestawieniem = lambda: czekaj_az(
        lambda: mgr.status()["p1"]["detail"], "przyczyna z logu charona")
    sterowanie.zestawienie = wynik(1, "", "initiate failed\n")
    sterowanie.zainstalowany = [False]
    mgr.connect(profil_ipsec(), None)

    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t("ipsec.authRejected")
    assert odmowa in stan["log"]
    assert szum not in stan["log"]


def test_ipsec_zerwany_tunel_po_kolejnych_brakach_sa(system, sterowanie, mgr):
    # brak, powrót (licznik od zera), potem trzy braki z rzędu
    sterowanie.zainstalowany = [False, True, False, False, False]
    mgr.connect(profil_ipsec(), None)
    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t("conn.ipsecDropped")
    pierwszy_brak = t("conn.saMissing", misses=1, total=ipsec.WATCH_MISSES)
    assert stan["log"].count(pierwszy_brak) == 2
    assert t("conn.saMissing", misses=ipsec.WATCH_MISSES, total=ipsec.WATCH_MISSES) in stan["log"]
    assert system.czekaj_na_proces("charon-systemd").sygnaly == [SIGTERM]


def test_ipsec_bez_obslugi_xfrm_w_jadrze(system, sterowanie, mgr):
    sterowanie.xfrm = False
    mgr.connect(profil_ipsec(), None)
    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t("conn.noXfrm")
    assert not system.uruchomione("charon-systemd")
    assert not os.path.exists(ipsec.config_dir("vpn1"))
    assert system.polecenia[-3:] == SPRZATANIE_VPN1


def test_ipsec_demon_pada_przy_starcie(system, sterowanie, mgr):
    def pada(proc):
        proc.stdout.wpisz("00[DMN] Starting IKE charon daemon (strongSwan 5.9.13)")
        proc.zakoncz(1)

    system.przy_starcie("charon-systemd", pada)
    mgr.connect(profil_ipsec(), None)
    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t("conn.daemonFailed")
    assert sterowanie.wywolania == []


def test_ipsec_odrzucona_konfiguracja(system, sterowanie, mgr):
    sterowanie.wczytanie = wynik(
        1, "", "loading connection 'fvpn' failed: invalid value for 'remote_addrs'\n")
    mgr.connect(profil_ipsec(), None)
    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t("conn.configFailed")
    assert "swanctl: loading connection 'fvpn' failed: invalid value for 'remote_addrs'" in stan["log"]
    assert system.czekaj_na_proces("charon-systemd").sygnaly == [SIGTERM]


def test_ipsec_zawieszony_swanctl(system, sterowanie, mgr):
    sterowanie.zestawienie = subprocess.TimeoutExpired(["swanctl", "--initiate"], 95)
    mgr.connect(profil_ipsec(), None)
    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t("conn.ipsecFailed", error=sterowanie.zestawienie)


def test_ipsec_nieudane_przekierowanie(system, sterowanie, mgr):
    system.przy_starcie("socat", zajety_port)
    mgr.connect(profil_ipsec(), None)
    stan = czekaj_na_stan(mgr, "p1", "error")
    assert stan["detail"] == t("conn.forwardsFailed",
                               error=t("conn.forwardFailed", port=13391, code=1))
    assert system.czekaj_na_proces("charon-systemd").sygnaly == [SIGTERM]


def test_ipsec_rozlaczenie_w_trakcie_zestawiania(system, sterowanie, mgr):
    sterowanie.przed_zestawieniem = lambda: mgr.disconnect("p1")
    mgr.connect(profil_ipsec(), None)
    stan = czekaj_na_stan(mgr, "p1", "disconnected")
    assert stan["detail"] == ""
    assert system.czekaj_na_proces("charon-systemd").sygnaly == [SIGTERM]
    assert not system.uruchomione("socat")


def test_ipsec_rozlaczenie_przed_startem_demona(system, sterowanie, mgr, monkeypatch):
    zapisz = ipsec.write_config

    def zapisz_i_rozlacz(*args, **kwargs):
        katalog = zapisz(*args, **kwargs)
        mgr.disconnect("p1")
        return katalog

    monkeypatch.setattr(ipsec, "write_config", zapisz_i_rozlacz)
    mgr.connect(profil_ipsec(), None)
    czekaj_na_stan(mgr, "p1", "disconnected")
    assert not system.uruchomione("charon-systemd")
    assert not os.path.exists(ipsec.config_dir("vpn1"))


# --- kod wysyłany przez bramę w trakcie logowania (#52) ---

def _potok():
    """Prawdziwy potok tekstowy, jak stdout procesu z Popen(text=True)."""
    r, w = os.pipe()
    return (os.fdopen(r, "r", errors="replace"),
            os.fdopen(w, "w", buffering=1))


def test_pytanie_o_kod_bez_konca_linii_dociera_od_razu():
    from connections import _client_lines
    czytaj, pisz = _potok()
    linie = _client_lines(czytaj)
    pisz.write("INFO:   Connected to gateway.\nTwo-factor authentication token: ")
    pisz.flush()
    # openfortivpn czeka teraz na kod — pytanie musi przyjść bez znaku nowej linii
    assert next(linie) == "INFO:   Connected to gateway."
    assert next(linie) == "Two-factor authentication token: "
    pisz.write("\nINFO:   Tunnel is up and running.\n")
    pisz.close()
    assert [x for x in linie if x.strip()] == ["INFO:   Tunnel is up and running."]


@pytest.mark.parametrize("linia, pytanie", [
    ("Two-factor authentication token: ", True),
    ("Please enter one-time password: ", True),
    ("ERROR:  Please check the password: ", False),
    ("INFO:   Two-factor authentication token: ", False),
    ("Two-factor authentication token:", False),
])
def test_rozpoznanie_pytania_o_kod(linia, pytanie):
    assert bool(OTP_PROMPT_RE.match(linia)) is pytanie


class _Proces:
    """Atrapa openfortivpn: stdout to prawdziwy potok, stdin zapamiętuje kod."""

    def __init__(self):
        self.stdout, self.pisz = _potok()
        self.stdin = io.StringIO()
        self.stdin.close = lambda: None   # zawartość ma przetrwać koniec połączenia
        self.returncode = None

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = 0
        return 0

    def terminate(self):
        self.pisz.close()
        self.returncode = -15


def _czekaj(warunek):
    koniec = time.monotonic() + 5
    while not warunek():
        assert time.monotonic() < koniec, "nie doczekano się"
        time.sleep(0.01)


def test_ssl_czeka_na_kod_z_emaila_i_przekazuje_go_klientowi(monkeypatch):
    import connections
    proc = _Proces()
    mgr = ConnectionManager()
    uruchomienia = []
    monkeypatch.setattr(connections.subprocess, "Popen",
                        lambda *a, **k: (uruchomienia.append(k), proc)[1])
    conn = Connection("p1", 1)
    mgr._connections["p1"] = conn
    profile = {"id": "p1", "host": "h", "username": "u", "password": "p",
               "token_mode": "email"}
    wynik = []
    watek = threading.Thread(target=lambda: wynik.append(mgr._run_ssl(conn, profile, None)))
    watek.start()

    proc.pisz.write("INFO:   Connected to gateway.\nTwo-factor authentication token: ")
    proc.pisz.flush()
    _czekaj(lambda: conn.state == "need_otp")
    assert uruchomienia[0]["stdin"] == connections.subprocess.PIPE  # kod idzie na stdin
    assert mgr.is_active("p1")
    assert mgr.status()["p1"]["state"] == "need_otp"

    mgr.send_otp("p1", "654321")
    assert proc.stdin.getvalue() == "654321\n"
    assert conn.state == "connecting"
    with pytest.raises(ConnectionError_):
        mgr.send_otp("p1", "654321")  # drugi raz nikt już nie pyta

    # po kodzie błędy logowania rozpoznajemy jak zwykle
    proc.pisz.write("\nERROR:  Could not authenticate to gateway.\n")
    proc.pisz.close()
    watek.join(5)
    assert wynik == [False]
    assert conn.detail == t("conn.authRejected")


def test_kod_tylko_gdy_polaczenie_na_niego_czeka():
    mgr = ConnectionManager()
    with pytest.raises(ConnectionError_):
        mgr.send_otp("brak", "123456")
    conn = Connection("p1", 1)
    conn.state = "connecting"
    mgr._connections["p1"] = conn
    with pytest.raises(ConnectionError_):
        mgr.send_otp("p1", "123456")


def test_rozlaczenie_w_trakcie_czekania_na_kod(monkeypatch):
    import connections
    monkeypatch.setattr(connections, "KILL_GRACE_SECONDS", 0)
    mgr = ConnectionManager()
    conn = Connection("p1", 1)
    conn.state = "need_otp"
    conn.vpn_proc = proc = _Proces()
    mgr._connections["p1"] = conn
    mgr.disconnect("p1")
    assert conn.state == "disconnecting"
    assert proc.pisz.closed  # klient dostał SIGTERM
