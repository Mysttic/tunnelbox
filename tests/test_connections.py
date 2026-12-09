"""Testy logiki połączeń niezależnej od sieci (tryby tokena, generowanie configu)."""

import io
import os
import pathlib
import sys
import threading
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "app"))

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


import pytest  # noqa: E402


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
