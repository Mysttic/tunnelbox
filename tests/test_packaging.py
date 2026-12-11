"""Testy pakietu instalacyjnego, plików compose i workflow wydania.

Skrypty startowe uruchamiają się u użytkowników (Windows, Mac, Linux), a workflow publikuje
to, co czytają zainstalowane już panele i instalatory — błąd wychodzi dopiero u nich.
"""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

from connections import LOCAL_PORT_MAX, LOCAL_PORT_MIN, local_host

ROOT = pathlib.Path(__file__).parent.parent
PS1_FILES = (sorted(ROOT.glob("*.ps1")) + sorted((ROOT / "packaging").glob("*.ps1"))
             + sorted((ROOT / ".github" / "scripts").glob("*.ps1")))


def tekst(sciezka: str) -> str:
    """Treść pliku z repozytorium. Pliki .ps1 mają BOM (test_ps1_ma_bom) — utf-8-sig go zdejmuje."""
    plik = ROOT / sciezka
    return plik.read_text(encoding="utf-8-sig" if plik.suffix == ".ps1" else "utf-8")


def bez_komentarzy(text: str) -> str:
    """Tekst bez linii-komentarzy (#) — żeby asercji nie spełniał sam opis w komentarzu."""
    return "".join(linia + "\n" for linia in text.splitlines() if not linia.lstrip().startswith("#"))


def joby(workflow: str) -> list[str]:
    kod = bez_komentarzy(workflow)
    return re.findall(r"^  ([\w-]+):$", kod[kod.index("\njobs:\n"):], re.M)


def job(workflow: str, nazwa: str) -> str:
    """Treść jednego joba (bez komentarzy) — od nagłówka do następnego joba."""
    kod = bez_komentarzy(workflow)
    kod = kod[kod.index("\njobs:\n"):]
    m = re.search(rf"^  {re.escape(nazwa)}:\n(.*?)(?=^  [\w-]+:$|\Z)", kod, re.M | re.S)
    assert m, f"brak joba {nazwa}"
    return m.group(1)


def kroki(job_text: str) -> list[str]:
    return re.split(r"\n(?=      - )", job_text)


def krok(job_text: str, nazwa: str) -> str:
    """Treść jednego kroku joba, po jego nazwie."""
    for k in kroki(job_text):
        if re.search(rf"^      - name: {re.escape(nazwa)}$", k, re.M):
            return k
    raise AssertionError(f"brak kroku {nazwa}")


def skrypt_kroku(krok_text: str) -> str:
    """Skrypt z bloku „run: |” kroku, bez wcięcia YAML-a."""
    m = re.search(r"^( *)run: \|\n", krok_text, re.M)
    assert m, "krok bez run: |"
    wciecie = len(m.group(1)) + 2
    linie = []
    for linia in krok_text[m.end():].splitlines():
        if linia.strip() and len(linia) - len(linia.lstrip()) < wciecie:
            break
        linie.append(linia[wciecie:])
    return "\n".join(linie) + "\n"


def bash_posix() -> str | None:
    """bash do uruchamiania kroków workflow. Na Windows tylko ten z Git for Windows:
    bash.exe z System32 to WSL, który nie widzi zmiennych środowiska ani ścieżek Windows."""
    sciezka = shutil.which("bash")
    if sciezka and sys.platform == "win32" and "system32" in sciezka.lower():
        return None
    return sciezka


def funkcja(ps1: str, nazwa: str) -> str:
    """Ciało funkcji PowerShella zdefiniowanej na najwyższym poziomie skryptu."""
    m = re.search(rf"^function {re.escape(nazwa)} \{{\n(.*?)^\}}", ps1, re.M | re.S)
    assert m, f"brak funkcji {nazwa}"
    return m.group(1)


def usluga(compose: str) -> str:
    m = re.search(r"^services:\n  ([\w-]+):$", bez_komentarzy(compose), re.M)
    assert m, "brak usługi w compose"
    return m.group(1)


def porty(compose: str) -> list[str]:
    blok = re.search(r"^    ports:\n((?:      .*\n)+)", bez_komentarzy(compose), re.M)
    assert blok, "brak sekcji ports"
    return [wpis.strip("\"'") for wpis in re.findall(r"^\s+- (\S+)", blok.group(1), re.M)]


WORKFLOW = tekst(".github/workflows/release.yml")
CI = tekst(".github/workflows/ci.yml")
POST_BMC = tekst(".github/workflows/post-bmc.yml")
LAUNCHER = tekst("packaging/update-launcher.ps1")

# Kanał aktualizacji od 3.1.0: wydania tego repozytorium, tag v<wersja>. Hub Mysttic/Mysttic
# (prefiks tunnelbox-v) czytają już tylko panele 3.0.0, a stoi tam na stałe kopia 3.1.0.
REPO = "Mysttic/tunnelbox"
HUB = "Mysttic/Mysttic"
PAGE = "https://programistticsolutions.com/tunnelbox/"

COMPOSE = ["docker-compose.yml", "docker-compose.build.yml", "packaging/docker-compose.yml"]
COMPOSE_Z_PORTAMI = ["docker-compose.yml", "packaging/docker-compose.yml"]


@pytest.mark.parametrize("path", PS1_FILES, ids=lambda p: p.name)
def test_ps1_ma_bom(path):
    """Windows PowerShell 5.1 czyta .ps1 bez BOM jako ANSI.

    Polskie znaki rozsypują się wtedy na ekranie, a znaki takie jak „—" potrafią
    rozjechać parsowanie stringów i wywalić skrypt błędem składni.
    """
    assert path.read_bytes()[:3] == b"\xef\xbb\xbf", (
        f"{path.name} musi być zapisany jako UTF-8 z BOM"
    )


@pytest.mark.parametrize("path", PS1_FILES, ids=lambda p: p.name)
def test_ps1_dekoduje_sie_jako_utf8(path):
    path.read_text(encoding="utf-8")


def test_pakiet_zawiera_helper_rdp():
    """Helper szybkiego łączenia RDP musi trafiać do paczki release."""
    assert (ROOT / "packaging" / "rdp-launcher.ps1").is_file()
    assert "rdp-launcher.ps1" in job(WORKFLOW, "release"), "helper nie jest kopiowany do paczki"


def test_pakiet_zawiera_helper_aktualizacji():
    """Helper protokołu tunnelbox-update:// musi trafiać do paczki release —
    bez niego przycisk „Zaktualizuj" w panelu nie ma czego uruchomić."""
    assert (ROOT / "packaging" / "update-launcher.ps1").is_file()
    assert "update-launcher.ps1" in job(WORKFLOW, "release"), "helper nie jest kopiowany do paczki"


def test_start_rejestruje_protokol_aktualizacji():
    """Rejestracja dzieje się przy starcie — użytkownik nic nie klika w konsoli."""
    text = tekst("packaging/start.ps1")
    assert "Enable-Updates" in text
    assert "HKCU:\\Software\\Classes\\tunnelbox-update" in text
    assert "update-launcher.ps1" in text


def test_panel_otwiera_protokoly_ktore_rejestruje_start():
    """Przyciski panelu otwierają adresy tunnelbox-update:// i tunnelbox-rdp://. Działają
    tylko wtedy, gdy start.ps1 zarejestrował w HKCU dokładnie te protokoły — przy rozjeździe
    nazw kliknięcie w panelu nic nie robi."""
    app = tekst("app/static/app.js")
    schematy = set(re.findall(r"\b([a-z][a-z0-9]*-[a-z]+)://", app))
    assert schematy == {"tunnelbox-update", "tunnelbox-rdp"}

    start = tekst("packaging/start.ps1")
    for schemat in schematy:
        assert f'"HKCU:\\Software\\Classes\\{schemat}"' in start, f"start.ps1 nie rejestruje {schemat}://"


def test_instalator_nie_ufa_danym_ze_strony():
    """Ze strony przychodzi sam numer wersji; adres pliku helper ustala sam
    i sprawdza, czy pochodzi ze strony wydań."""
    text = LAUNCHER
    assert r"-notmatch '^\d+\.\d+\.\d+$'" in text, "brak walidacji numeru wersji"
    assert "StartsWith($DownloadPrefix" in text, "brak sprawdzenia pochodzenia pliku"


def test_instalator_przyjmuje_pliki_tylko_z_wydan_repozytorium():
    """Pochodzenie pliku sprawdza prefiks strony wydań tego samego repozytorium, które helper
    odpytuje. GitHub nie rozróżnia wielkości liter w nazwie właściciela i repozytorium, a API
    zwraca postać kanoniczną (Mysttic/tunnelbox): porównanie z rozróżnianiem wielkości liter
    odrzuciłoby każdą paczkę, gdyby zapis w skrypcie i w API się rozjechały, i przycisk
    „Zaktualizuj" przestałby działać wszystkim naraz.

    Adres API jest parametrem z produkcyjną wartością domyślną (test z atrapą na localhost,
    Mysttic/tunnelbox#21), a prefiks pobierania nie: z podstawionego API plik też przyjdzie
    tylko ze strony wydań."""
    assert (
        "$downloadUrl.StartsWith($DownloadPrefix, [StringComparison]::OrdinalIgnoreCase)" in LAUNCHER
    )
    parametry = re.search(r"^param\((.*?)^\)$", LAUNCHER, re.M | re.S)
    assert parametry, "brak bloku param"
    api = re.search(r"^    \[string\]\$ReleasesApi = 'https://api\.github\.com/repos/([^/']+/[^/']+)/releases",
                    parametry.group(1), re.M)
    pobieranie = re.search(
        r"^\$DownloadPrefix = 'https://github\.com/([^/']+/[^/']+)/releases/download/'$", LAUNCHER, re.M
    )
    assert api and pobieranie, "brak adresu API albo prefiksu pobierania"
    assert api.group(1) == pobieranie.group(1) == REPO
    assert "DownloadPrefix" not in parametry.group(1)
    assert "$ReleasesApi =" not in LAUNCHER[parametry.end():], "skrypt nadpisuje parametr z adresem API"


def test_start_nie_cofa_wersji():
    """Po aktualizacji z panelu folder ze starą paczką zostaje na dysku. Odpalony
    przez pomyłkę nie może po cichu przywrócić starszej wersji."""
    text = tekst("packaging/start.ps1")
    assert "Get-ImageVersion" in text
    assert "$runningVersion -gt $desiredVersion" in text


def test_start_dziala_pod_helperem_aktualizacji():
    """Helper aktualizacji ustawia $ErrorActionPreference = 'Stop', a uruchomiony przez niego
    start.ps1 tę wartość dziedziczy. Windows PowerShell 5.1 zamienia wtedy wpis dockera na
    stderr (np. „No such object" dla kontenera, którego nie ma) w błąd przerywający, mimo
    2>$null, i instalacja urywa się na pierwszym takim wywołaniu. Skrypt musi sam przywrócić
    'Continue' i sprawdzać $LASTEXITCODE."""
    text = tekst("packaging/start.ps1")
    assert re.search(r"^\$ErrorActionPreference = 'Continue'$", text, re.M)


def test_kontrakt_wydania_jest_ten_sam_w_trzech_miejscach():
    """Repozytorium, tag, nazwa pliku i folder w paczce są czytane przez trzy programy:
    workflow (tworzy wydanie), panel (app/updates.py) i instalator (update-launcher.ps1).
    Zmiana w jednym miejscu bez pozostałych psuje aktualizację osobom, które już mają
    program, a dowiedzą się o tym dopiero wtedy, gdy przestanie działać.

    Kontrakt: wydania repozytorium Mysttic/tunnelbox, tag v<wersja>, plik
    tunnelbox-<wersja>.zip, a w nim folder tunnelbox-<wersja>/ ze start.ps1.
    """
    panel = (ROOT / "app" / "updates.py").read_text(encoding="utf-8")
    version = job(WORKFLOW, "version")
    release = job(WORKFLOW, "release")

    # repozytorium z wydaniami: to, w którym job release je tworzy (akcja bez repository:)
    assert f'RELEASES_REPO = "{REPO}"' in panel
    assert f"api.github.com/repos/{REPO}/releases" in LAUNCHER
    assert "uses: softprops/action-gh-release@" in release
    assert "repository:" not in release

    # tag: v<wersja>
    assert 'echo "tag=v$VERSION" >> "$GITHUB_OUTPUT"' in version
    assert "tag_name: ${{ env.TAG }}" in release
    assert 'TAG_PREFIX = "v"' in panel
    assert "$TagPrefix = 'v'" in LAUNCHER
    assert '$tag = "$TagPrefix$version"' in LAUNCHER

    # nazwa paczki: tunnelbox-<wersja>.zip
    assert 'PKG="tunnelbox-${VERSION}"' in release
    assert "files: dist/tunnelbox-${{ env.VERSION }}.zip" in release
    assert r'ASSET_RE = re.compile(r"^tunnelbox-\d+\.\d+\.\d+\.zip$")' in panel
    assert '$assetName = "tunnelbox-$version.zip"' in LAUNCHER

    # folder w paczce: tunnelbox-<wersja>/ ze start.ps1 na wierzchu, bo instalator go uruchamia
    assert 'zip -r "$PKG.zip" "$PKG"' in release
    assert re.search(r'^\s*cp [^\n]*packaging/start\.ps1[^\n]* "dist/\$PKG/"$', release, re.M)
    assert '$target = Join-Path $VersionsDir "tunnelbox-$version"' in LAUNCHER
    assert "$start = Join-Path $target 'start.ps1'" in LAUNCHER

    # „Co nowego" w panelu i komunikaty instalatora: ta sama strona projektu
    assert f'PAGE_URL = "{PAGE}"' in panel
    assert f"$PageUrl = '{PAGE}'" in LAUNCHER


@pytest.mark.parametrize("plik", sorted((ROOT / ".github" / "workflows").glob("*.yml")),
                         ids=lambda p: p.name)
def test_workflow_nie_publikuje_na_hubie(plik):
    """Od 3.2.0 wydania nie trafiają na hub Mysttic/Mysttic. Stoi tam na stałe
    tunnelbox-v3.1.0: panele 3.0.0, które pytają tylko hub, aktualizują się przez nie do 3.1.0,
    a ta czyta już wydania tego repozytorium. Workflow nie ma więc po co sięgać do huba ani
    trzymać sekretu HUB_TOKEN z prawem zapisu w innym repozytorium, a sprzątanie starszych
    kopii, jak w dawnym jobie site, zabrałoby panelom 3.0.0 jedyną drogę na nowy kanał
    (docs/RELEASING.md)."""
    kod = bez_komentarzy(plik.read_text(encoding="utf-8"))
    # DOCKERHUB_TOKEN to inny sekret: \b nie pozwala mu pasować
    assert not re.search(r"\bHUB_TOKEN\b", kod, re.I)
    # GitHub nie rozróżnia wielkości liter w nazwie repozytorium
    assert HUB.lower() not in kod.lower()


def test_obraz_zawiera_plik_wersji():
    """Panel czyta numer wersji z pliku obok kodu — bez tego pokazywałby „dev"."""
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY VERSION /app/VERSION" in dockerfile
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    assert "VERSION" not in dockerignore, "VERSION nie może być wykluczony z kontekstu"


def test_obraz_instaluje_tylko_kola_z_etapu_wheels():
    """Na linux/arm/v7 cffi nie ma gotowego koła na PyPI i kompiluje się ze źródeł, a kompilator
    jest tylko w etapie wheels. Końcowy etap, który sięgnąłby do PyPI, próbowałby na arm/v7
    kompilować bez gcc — a na amd64 nic by tego nie zdradziło."""
    dockerfile = tekst("Dockerfile")
    assert re.search(r"^FROM \S+ AS wheels$", dockerfile, re.M)
    assert "pip3 wheel" in dockerfile
    assert "from=wheels" in dockerfile
    assert "--no-index --find-links /tmp/wheels" in dockerfile


def test_licencje_trafiaja_do_obrazu_i_paczki():
    """Obraz i paczka zawierają programy na GPL (openfortivpn, strongSwan, socat) — razem
    z nimi idzie informacja o licencjach i dokładnych wersjach, po których da się odszukać
    źródła. .dockerignore wyklucza *.md, więc bez wyjątku dla THIRD_PARTY.md COPY
    w Dockerfile przerwałby budowanie obrazu."""
    assert (ROOT / "LICENSE").is_file()
    assert (ROOT / "THIRD_PARTY.md").is_file()

    dockerfile = tekst("Dockerfile")
    assert "COPY LICENSE THIRD_PARTY.md /usr/share/doc/tunnelbox/" in dockerfile
    assert "> /usr/share/doc/tunnelbox/third-party-versions.txt" in dockerfile

    ignore = tekst(".dockerignore").split()
    assert "LICENSE" not in ignore
    assert "THIRD_PARTY.md" not in ignore
    if "*.md" in ignore:
        # wyjątek działa tylko wtedy, gdy stoi PO wzorcu, który znosi
        assert "!THIRD_PARTY.md" in ignore[ignore.index("*.md"):], "THIRD_PARTY.md wykluczony z kontekstu"

    release = job(WORKFLOW, "release")
    assert 'cp LICENSE THIRD_PARTY.md "dist/$PKG/"' in release
    assert "/usr/share/doc/tunnelbox/third-party-versions.txt" in release
    assert '"dist/$PKG/THIRD_PARTY_VERSIONS.txt"' in release


def test_brak_recznych_skryptow_wlacz_wylacz():
    """Włączanie/wyłączanie odbywa się w panelu — nie ma skryptów do klikania."""
    leftovers = list((ROOT / "packaging").glob("*szybkie-rdp*"))
    assert not leftovers, f"pozostały ręczne skrypty: {[p.name for p in leftovers]}"


PANEL_NAME_URL = "http://tunnelbox.localhost:25263"
PANEL_IP_URL = "http://127.0.0.1:25263"


@pytest.mark.parametrize("compose", COMPOSE_Z_PORTAMI)
def test_panel_ma_wlasny_port(compose):
    """Panel nie może siedzieć na pospolitym 8080 — adres ma być rozpoznawalny.
    Na tym porcie helper aktualizacji sprawdza też, czy nowa wersja wstała."""
    text = (ROOT / compose).read_text(encoding="utf-8")
    assert "127.0.0.1:25263:8080" in text
    assert "127.0.0.1:8080:8080" not in text


@pytest.mark.parametrize("compose", COMPOSE_Z_PORTAMI)
def test_porty_tylko_na_petli_zwrotnej(compose):
    """Kontener jest uprzywilejowany, a panel trzyma hasła do VPN-ów — z sieci ma być
    nieosiągalny; wpis bez adresu („25263:8080") słuchałby na wszystkich interfejsach.
    Pula musi pokrywać się z adresami, które panel przydziela maszynom (local_host
    w app/connections.py) — inaczej przekierowanie danej maszyny „działa", a nic na
    jej adresie nie słucha."""
    wpisy = porty(tekst(compose))
    for wpis in wpisy:
        assert re.fullmatch(r"127\.0\.0\.\d{1,3}:\d+:\d+", wpis), f"port poza pętlą zwrotną: {wpis}"
    pula = [f"{local_host(p)}:{p}:{p}" for p in range(LOCAL_PORT_MIN, LOCAL_PORT_MAX + 1)]
    assert wpisy == ["127.0.0.1:25263:8080", *pula]


@pytest.mark.parametrize("compose", COMPOSE)
def test_compose_bez_starej_nazwy(compose):
    """Stara nazwa usługi, kontenera albo obrazu to ślad po niedokończonej zmianie nazwy.
    Usługa wszędzie nazywa się tak samo, bo nakładka docker-compose.build.yml nadpisuje ją
    po nazwie."""
    text = tekst(compose)
    assert "fortivpn" not in bez_komentarzy(text).lower()
    assert usluga(text) == "tunnelbox"


def test_compose_z_rejestru():
    """docker-compose.yml w katalogu głównym to instalacja jednym poleceniem dla każdego:
    obraz z GHCR (nazwa wyłącznie małymi literami — inaczej „invalid reference format"),
    bez budowania. TUNNELBOX_INSTALL: registry przełącza pasek aktualizacji w panelu na
    podpowiedź „docker compose pull" — przycisk „Zaktualizuj" ściągnąłby paczkę ZIP obok."""
    kod = bez_komentarzy(tekst("docker-compose.yml"))
    assert "image: ghcr.io/mysttic/tunnelbox:latest" in kod
    assert "container_name: tunnelbox" in kod
    assert "TUNNELBOX_INSTALL: registry" in kod
    assert "build:" not in kod


def test_compose_ze_zrodel_buduje_obraz_lokalnie():
    """Nakładka dla uruchomienia ze źródeł: budowanie z Dockerfile zamiast obrazu z rejestru
    i własny tag tunnelbox:dev — lokalny build nie może podszyć się pod obraz z GHCR."""
    kod = bez_komentarzy(tekst("docker-compose.build.yml"))
    assert re.search(r"^    build: \.$", kod, re.M)
    assert "image: tunnelbox:dev" in kod
    assert "TUNNELBOX_INSTALL: source" in kod


@pytest.mark.parametrize("start", ["start.sh", "start.ps1"])
def test_start_ze_zrodel_uzywa_obu_plikow_compose(start):
    """Ze źródeł panel ma wstać z kodu w repozytorium — sam docker-compose.yml pobrałby
    ghcr.io/mysttic/tunnelbox:latest."""
    text = tekst(start)
    assert "docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build" in text


def test_paczka_uruchamia_obraz_ktory_ma_w_sobie():
    """Compose paczki ma pull_policy: never. Jeśli tag podstawiony za __IMAGE__ różni się od
    tagu obrazu zapisanego w paczce (docker save), albo plik obrazu nazywa się inaczej, niż
    szukają go skrypty startowe, panel nie wstanie u nikogo, kto rozpakował ZIP. Brak
    TUNNELBOX_INSTALL oznacza dla panelu instalację z paczki (przycisk „Zaktualizuj")."""
    kod = bez_komentarzy(tekst("packaging/docker-compose.yml"))
    assert "image: __IMAGE__" in kod
    assert "container_name: tunnelbox" in kod
    assert "pull_policy: never" in kod
    assert "TUNNELBOX_INSTALL" not in kod

    release = job(WORKFLOW, "release")
    assert "VERSION: ${{ needs.version.outputs.version }}" in release
    assert "tags: tunnelbox:${{ env.VERSION }}" in release
    assert 'sed "s#__IMAGE__#tunnelbox:${VERSION}#g" packaging/docker-compose.yml' in release
    assert 'docker save "tunnelbox:${VERSION}" | gzip > "dist/$PKG/tunnelbox-image-${VERSION}.tar.gz"' in release

    ps1 = tekst("packaging/start.ps1")
    sh = tekst("packaging/start.sh")
    assert '-Filter "tunnelbox-image-*.tar.gz"' in ps1
    assert "ls tunnelbox-image-*.tar.gz" in sh
    # stare obrazy sprząta to samo repozytorium, z którego pochodzi obraz paczki, i tylko
    # tagi z numerem wersji: tunnelbox:dev zbudowany ze źródeł zostaje
    assert "$ImageRepository = 'tunnelbox'" in ps1
    assert r"$tag -match ':\d+\.\d+\.\d+$'" in ps1
    assert 'remove_version_tags tunnelbox "$DESIRED"' in sh
    assert "grep -E ':[0-9]+\\.[0-9]+\\.[0-9]+$'" in sh


# Dawna nazwa programu (FortiVPN 2) w kodzie: w adresie panelu, nazwie kontenera, katalogu
# danych, protokole, zmiennej albo repozytorium. Tunnelbox nie przejmuje instalacji sprzed
# zmiany nazwy (to czysta instalacja, połączenia przenosi eksport i import), więc stara
# nazwa nie ma tu żadnego uzasadnionego użycia. openfortivpn to klient SSL-VPN w obrazie.
STARA_NAZWA = re.compile(r"(?<!open)fortivpn", re.I)
KOD = sorted({
    *ROOT.glob("start.*"),
    *ROOT.glob("docker-compose*.yml"),
    ROOT / "entrypoint.sh",
    ROOT / "Dockerfile",
    *(ROOT / "packaging").glob("start.*"),
    *(ROOT / "packaging").glob("*.ps1"),
    ROOT / "packaging" / "docker-compose.yml",
    *(ROOT / "tools").glob("*"),
    *(ROOT / "app").glob("*.py"),
    *(ROOT / "app" / "static").glob("*"),
    *(ROOT / ".github" / "workflows").glob("*.yml"),
})


@pytest.mark.parametrize("plik", KOD, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_kod_bez_starej_nazwy(plik):
    """Pominięta zmiana nazwy w skrypcie wychodzi dopiero u użytkownika — np. przeglądarka
    otwiera stary adres albo compose nie dostaje katalogu danych, bo czyta inną zmienną."""
    text = plik.read_text(encoding="utf-8-sig")
    znalezione = sorted({m.group(0) for m in STARA_NAZWA.finditer(text)})
    assert not znalezione, f"{plik.name}: stara nazwa {znalezione}"


def test_skrypty_otwieraja_nazwe_ale_odpytuja_po_ip():
    """Nazwę *.localhost rozwiązują przeglądarki, ale NIE resolver .NET/PowerShell.
    Przeglądarkę otwieramy więc po nazwie, a panel odpytujemy po adresie IP."""
    ps1 = tekst("packaging/start.ps1")
    assert f'Start-Process "{PANEL_NAME_URL}"' in ps1
    assert f"'{PANEL_IP_URL}/api/vault'" in ps1, "PowerShell musi odpytywać po IP"
    # helper aktualizacji czeka na nową wersję tak samo — po IP
    assert f"$PanelApi = '{PANEL_IP_URL}/api/vault'" in LAUNCHER
    for nazwa, text in [("start.ps1", ps1), ("update-launcher.ps1", LAUNCHER)]:
        for linia in text.splitlines():
            if "Invoke-RestMethod" in linia or "$PanelApi =" in linia:
                assert ".localhost" not in linia, f"{nazwa} odpytuje po nazwie: {linia.strip()}"

    sh = tekst("packaging/start.sh")
    assert f'URL="{PANEL_NAME_URL}"' in sh
    assert f'API="{PANEL_IP_URL}"' in sh
    assert '"$API/api/vault"' in sh


def test_dane_uzytkownika_poza_folderem_programu():
    """Sejf musi leżeć poza paczką — inaczej rozpakowanie nowej wersji obok starej
    startuje z pustą konfiguracją. Katalog trafia do compose przez TUNNELBOX_DATA,
    więc zmienna musi być ustawiona przed docker compose up."""
    compose = tekst("packaging/docker-compose.yml")
    assert '"${TUNNELBOX_DATA:-./data}:/data"' in compose

    ps1 = tekst("packaging/start.ps1")
    assert "$AppHome = Join-Path $env:LOCALAPPDATA 'Tunnelbox'" in ps1
    assert "$DataDir = Join-Path $AppHome 'data'" in ps1
    assert "$env:TUNNELBOX_DATA = " in ps1
    assert ps1.index("$env:TUNNELBOX_DATA = ") < ps1.index("docker compose up -d")

    sh = tekst("packaging/start.sh")
    assert 'DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/tunnelbox/data"' in sh
    assert 'export TUNNELBOX_DATA="$DATA_DIR"' in sh
    assert sh.index("export TUNNELBOX_DATA=") < sh.index("docker compose up -d")


@pytest.mark.parametrize("start", ["packaging/start.ps1", "packaging/start.sh"],
                         ids=["windows", "unix"])
def test_aktualizacja_sprzata_poprzednia_wersje(start):
    """Aktualizacja ma sama usunąć stary kontener i obraz oraz przenieść sejf."""
    text = tekst(start)
    assert "vault.enc" in text, "brak migracji sejfu"
    assert "rm -f" in text, "brak usuwania starego kontenera"
    assert "rmi" in text, "brak usuwania starego obrazu"
    # sprzątanie tylko przy realnej zmianie wersji obrazu
    assert "Config.Image" in text, "brak porównania wersji obrazu"


def test_start_bierze_sejf_najpierw_z_wlasnego_katalogu_danych():
    """Kopia robocza na czas instalacji powstaje z pierwszego znalezionego sejfu. Bieżąca
    konfiguracja musi być pierwsza: inaczej aktualizacja wzięłaby starszy sejf z folderu
    sąsiedniej paczki i nadpisała nim nowszy."""
    kandydaci = funkcja(tekst("packaging/start.ps1"), "Get-VaultCandidates")
    assert kandydaci.index("$dirs += $DataDir") < kandydaci.index("Get-ContainerDataPath $ContainerName")

    petla = next(linia for linia in tekst("packaging/start.sh").splitlines()
                 if linia.startswith("for candidate in "))
    assert petla.startswith('for candidate in "$DATA_DIR" ')


def test_helper_sprzata_tylko_foldery_paczek():
    """Po udanej aktualizacji helper kasuje stare paczki, wyłącznie foldery tunnelbox-X.Y.Z
    we własnym katalogu wersji. Szerszy wzorzec albo inny katalog skasowałby folder, który
    użytkownik sam rozpakował."""
    assert "$VersionsDir = Join-Path $AppHome 'versions'" in LAUNCHER
    assert r"$_.Name -match '^tunnelbox-\d+\.\d+\.\d+$'" in LAUNCHER
    przegladane = [linia.strip() for linia in bez_komentarzy(LAUNCHER).splitlines() if "Get-ChildItem" in linia]
    assert przegladane and all("-LiteralPath $VersionsDir " in linia for linia in przegladane), przegladane


@pytest.mark.parametrize("start", ["start.ps1", "packaging/start.ps1"], ids=["dev", "pakiet"])
def test_start_rejestruje_protokol_rdp(start):
    """Rejestracja protokołu ma dziać się automatycznie przy starcie —
    użytkownik nie powinien uruchamiać niczego ręcznie z konsoli."""
    text = tekst(start)
    assert "Enable-FastRdp" in text
    assert "HKCU:\\Software\\Classes\\tunnelbox-rdp" in text
    assert "rdp-launcher.ps1" in text


def test_konfiguracja_dla_rejestru_rejestruje_to_samo_co_start():
    """Instalacja z rejestru nie ma start.bat: protokół rejestruje skrypt, który podaje
    panel (/api/fast-rdp/setup.ps1). Wpis w HKCU musi być identyczny jak ze start.ps1 —
    inaczej każda zmiana instalacji (ZIP po rejestrze i odwrotnie) nadpisywałaby go
    na zmianę, a helper leżałby w dwóch miejscach."""
    setup = bez_komentarzy(tekst("packaging/fast-rdp-setup.ps1"))
    start = bez_komentarzy(tekst("start.ps1"))
    polecenie = re.search(r"^\s*(\$command = .+)$", start, re.M).group(1)
    assert polecenie in setup
    assert '"HKCU:\\Software\\Classes\\tunnelbox-rdp"' in setup
    assert "Join-Path $env:LOCALAPPDATA 'Tunnelbox'" in setup
    assert "'rdp-launcher.ps1'" in setup
    assert "__RDP_LAUNCHER_BASE64__" in setup
    # przez iex skrypt działa w sesji użytkownika — nic nie może w niej zostać
    assert setup.lstrip().startswith("& {"), "skrypt ma być w całości blokiem & { … }"


def test_obraz_zawiera_skrypt_konfiguracji_rdp():
    """Panel w obrazie z rejestru podaje skrypt i helper — oba muszą być w obrazie."""
    dockerfile = bez_komentarzy(tekst("Dockerfile"))
    kopia = next(linia for linia in dockerfile.splitlines() if "/app/packaging/" in linia)
    assert "packaging/rdp-launcher.ps1" in kopia and "packaging/fast-rdp-setup.ps1" in kopia
    assert "packaging" not in (ROOT / ".dockerignore").read_text(encoding="utf-8")


def test_obrazy_trafiaja_do_rejestru_na_trzy_architektury():
    """Instalacja z rejestru (docker-compose.yml) ciągnie ghcr.io/mysttic/tunnelbox:latest
    na każdym komputerze: Mac z Apple Silicon i Raspberry Pi potrzebują arm64 i arm/v7.
    Tagi semver biorą wersję jawnie (value=v<wersja>) — push do main nie jest tagiem, więc
    bez tego zostałby sam latest."""
    images = job(WORKFLOW, "images")
    assert re.search(r"^    needs: version$", images, re.M)
    assert "if: needs.version.outputs.publishing == 'true'" in images
    assert "packages: write" in images
    assert "platforms: linux/amd64,linux/arm64,linux/arm/v7" in images
    assert "push: true" in images
    assert re.search(r"type=semver,pattern=\{\{version\}\},value=v\S+", images)
    assert re.search(r"type=semver,pattern=\{\{major\}\}\.\{\{minor\}\},value=v\S+", images)
    assert "type=raw,value=latest" in images

    # dokładnie ten obraz, którego używa compose z rejestru
    compose = bez_komentarzy(tekst("docker-compose.yml"))
    obraz = re.search(r"^    image: (\S+):latest$", compose, re.M).group(1)
    assert obraz == "ghcr.io/mysttic/tunnelbox"
    assert f"GHCR_IMAGE: {obraz}" in images


def test_docker_hub_tylko_z_sekretami():
    """Docker Hub jest dodatkiem: bez sekretów DOCKERHUB_* (albo z wygasłym tokenem)
    logowanie pada. Gdyby siedziało w jobie images, pociągnęłoby za sobą cały job — obraz
    nie trafiłby nawet do GHCR, z którego korzysta compose, a wydanie by nie powstało.
    Dlatego osobny job, który kopiuje gotowe tagi z GHCR i nikt na niego nie czeka."""
    images = job(WORKFLOW, "images")
    assert "DOCKERHUB" not in images
    assert "docker.io" not in images

    hub = job(WORKFLOW, "dockerhub")
    assert "DOCKERHUB_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}" in hub
    assert "DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}" in hub
    assert "${{ vars.DOCKERHUB_REPOSITORY || 'programistticsolutions/tunnelbox' }}" in hub
    # bez przebudowy — ten sam manifest co w GHCR
    assert 'docker buildx imagetools create "$@" "$GHCR_IMAGE:$VERSION"' in hub
    assert "docker/build-push-action" not in hub

    # wszystko poza sprawdzeniem sekretów działa tylko z nimi
    for krok in kroki(hub)[1:]:
        if krok.lstrip().startswith("- name: Sekrety Docker Hub"):
            continue
        assert "if: steps.enabled.outputs.on == 'true'" in krok, krok
    assert any("peter-evans/dockerhub-description" in krok for krok in kroki(hub))

    # wydanie nie czeka na Docker Hub
    needs = re.search(r"^    needs: (.*)$", job(WORKFLOW, "release"), re.M).group(1)
    assert "dockerhub" not in needs


def test_wydanie_powstaje_po_obrazie_w_rejestrze():
    """Wydanie w tym repozytorium jest kanałem aktualizacji: panel z rejestru, gdy je
    zobaczy, każe zrobić docker compose pull. Wydanie opublikowane przed obrazem w GHCR
    (budowa na trzy architektury trwa do godziny) kazałoby ściągnąć wersję, której jeszcze
    nie ma. Dlatego release czeka na images."""
    needs = re.search(r"^    needs: \[([^\]]*)\]$", job(WORKFLOW, "release"), re.M)
    assert needs and "images" in {n.strip() for n in needs.group(1).split(",")}
    # tag na zbudowanym commicie — release powstaje później, main mógł się w tym czasie ruszyć
    assert "target_commitish: ${{ github.sha }}" in job(WORKFLOW, "release")


@pytest.mark.parametrize("nazwa", ["images", "release", "dockerhub"])
def test_latest_tylko_dla_najnowszego_wydania(nazwa):
    """Ponowne uruchomienie nieudanego przebiegu starszego wydania (Re-run failed jobs,
    gdy wyszła już nowsza wersja) nie może niczego cofnąć: ani latest i X.Y w rejestrze,
    ani „Latest" na GitHubie (na nie wskazują linki /releases/latest), ani opisu na Docker
    Hub. Decyzja zapada w każdym z tych jobów w chwili jego uruchomienia, a nie z wyjść
    innego joba, które „Re-run failed jobs" bierze z pierwszego przebiegu."""
    tekst_joba = job(WORKFLOW, nazwa)
    # błąd sieci przy ls-remote przerywa job, zamiast udawać pustą listę tagów
    assert "REMOTE=\"$(git ls-remote --tags --refs origin 'refs/tags/v*')\"" in tekst_joba
    assert "sort -V" in tekst_joba
    if nazwa == "images":
        assert "flavor: latest=false" in tekst_joba
        assert "type=raw,value=latest,enable=${{ steps.newest.outputs.latest }}" in tekst_joba
        assert ",enable=${{ steps.newest.outputs.minor }}" in tekst_joba
    elif nazwa == "release":
        assert "make_latest: ${{ steps.newest.outputs.latest }}" in tekst_joba
    elif nazwa == "dockerhub":
        assert 'if [ "$LATEST" = "true" ]' in tekst_joba
        assert 'if [ "$MINOR" = "true" ]' in tekst_joba
        opis = next(k for k in kroki(tekst_joba) if "peter-evans/dockerhub-description" in k)
        assert "steps.newest.outputs.latest == 'true'" in opis


def test_nieudane_wydanie_zaklada_zgloszenie():
    """Wydanie, które padło w połowie (obraz jest w GHCR, a ZIP-a albo kopii na Docker Hub
    nie ma), ma być widać w Issues, bo czerwony przebieg w Actions łatwo przeoczyć. Każdy
    job wydania musi być w needs, inaczej jego awaria przejdzie bez zgłoszenia, a job
    w needs, którego nie ma w pliku, unieważnia cały workflow."""
    raport = job(WORKFLOW, "report-failure")
    # job po przekroczeniu timeout-minutes kończy się jako „cancelled", nie „failure"
    assert re.search(r"^    if: failure\(\) \|\| \(!cancelled\(\) && contains\(needs\.\*\.result, 'cancelled'\)\)$",
                     raport, re.M)
    assert "cancelled) FAILED=" in raport
    needs = re.search(r"^    needs: \[([^\]]*)\]$", raport, re.M)
    assert needs, "brak needs w report-failure"
    pilnowane = {nazwa.strip() for nazwa in needs.group(1).split(",")}
    assert {"version", "images", "release", "dockerhub"} <= pilnowane
    # szkic posta BMC to nie wydanie: jego błąd nie zakłada zgłoszenia (test niżej)
    assert set(joby(WORKFLOW)) - {"report-failure", "post-bmc"} <= pilnowane
    assert "post-bmc" not in pilnowane
    assert pilnowane <= set(joby(WORKFLOW)), pilnowane - set(joby(WORKFLOW))
    # zgłoszenie podaje wynik każdego pilnowanego joba i żadnego innego
    wyniki = re.findall(r"^      RESULT_\w+: \$\{\{ needs\.([\w-]+)\.result \}\}$", raport, re.M)
    assert set(wyniki) == pilnowane
    assert "issues: write" in raport
    assert "gh label create release-failed" in raport
    assert "--label release-failed" in raport
    assert 'TITLE="Release v$VERSION failed"' in raport


def test_szkic_posta_bmc_po_wydaniu():
    """Po każdym wydaniu powstaje szkic posta Buy Me a Coffee w kalendarzu Notion
    (Mysttic/tunnelbox#16). Workflow post-bmc.yml woła job post-bmc, a nie zdarzenie
    release: published, bo wydanie tworzy GITHUB_TOKEN, a jego zdarzenia nie uruchamiają innych
    workflow. Błąd Notion nie może oznaczyć wydania jako nieudanego ani założyć zgłoszenia:
    krok ma continue-on-error, skrypt kończy się kodem 0, a report-failure na post-bmc nie
    czeka. Workflow dostaje tylko dwa sekrety Notion."""
    post = job(WORKFLOW, "post-bmc")
    assert "uses: ./.github/workflows/post-bmc.yml" in post
    needs = re.search(r"^    needs: \[([^\]]*)\]$", post, re.M)
    assert needs and "release" in {n.strip() for n in needs.group(1).split(",")}
    assert "if: needs.version.outputs.publishing == 'true'" in post
    assert "version: ${{ needs.version.outputs.version }}" in post
    sekrety = re.findall(r"^      (\w+): \$\{\{ secrets\.(\w+) \}\}$", post, re.M)
    assert sekrety == [("NOTION_TOKEN", "NOTION_TOKEN"),
                       ("NOTION_CALENDAR_DATA_SOURCE_ID", "NOTION_CALENDAR_DATA_SOURCE_ID")]

    kod = bez_komentarzy(POST_BMC)
    assert re.search(r"^  workflow_call:$", kod, re.M)
    assert re.search(r"^  workflow_dispatch:$", kod, re.M)
    assert re.search(r"^permissions:\n  contents: read$", kod, re.M)
    assert "continue-on-error: true" in kod
    assert "./.github/scripts/post-bmc.ps1 -Version" in kod
    skrypt = tekst(".github/scripts/post-bmc.ps1")
    assert re.search(r"^exit 0$", skrypt, re.M), "błąd Notion ma kończyć skrypt ostrzeżeniem"
    assert (ROOT / ".github" / "scripts" / "post-bmc-test.ps1").is_file()

    # Wpis przed wydaniem (Mysttic/tunnelbox#40): link to adres PR-a wydania do pola Link,
    # a ref to gałąź wersji, z której przychodzi CHANGELOG.md z sekcją tej wersji
    wywolanie = re.search(r"^  workflow_call:\n(.*?)^  \w", kod, re.M | re.S).group(1)
    assert re.findall(r"^      (\w+):$", wywolanie, re.M) == [
        "version", "link", "ref", "NOTION_TOKEN", "NOTION_CALENDAR_DATA_SOURCE_ID"]
    assert "ref: ${{ inputs.ref }}" in kod
    assert "LINK: ${{ inputs.link }}" in kod
    assert "if ($env:LINK) { $options.PullRequestUrl = $env:LINK }" in kod
    assert "[string]$PullRequestUrl" in skrypt
    # przed wydaniem skrypt nie pyta GitHuba o wydanie, którego jeszcze nie ma
    glowna = funkcja(skrypt, "Invoke-Main")
    assert glowna.index("if ($PullRequestUrl)") < glowna.index("Get-Release")


ZAMKNIECIE = tekst(".github/workflows/zamkniecie-wersji.yml")


def test_zamkniecie_wersji_przy_otwarciu_pr_z_galezi_wersji_do_main():
    """Otwarcie i ponowne otwarcie PR-a z release/X.Y.Z do main domyka wersję
    (Mysttic/tunnelbox#40): numer na develop, scalenie do gałęzi wersji, strażnik i testy,
    jeden push obu gałęzi, status gotowości i wpis „Post BMC”. Jedno zamknięcie naraz, bez
    anulowania, bo każde wypycha commit do develop. Tylko GITHUB_TOKEN, prawo zapisu ma
    tylko job zamknięcia, a nic nie trafia na main."""
    kod = bez_komentarzy(ZAMKNIECIE)
    on = re.search(r"^on:\n(.*?)^\S", kod, re.M | re.S).group(1)
    assert re.findall(r"^  (\w+):", on, re.M) == ["pull_request"]
    assert "    types: [opened, reopened]\n" in on
    assert "    branches: [main]\n" in on
    assert re.search(r"^permissions:\n  contents: read$", kod, re.M)
    assert re.search(r"^concurrency:\n  group: zamkniecie-wersji\n  cancel-in-progress: false$", kod, re.M)
    assert joby(ZAMKNIECIE) == ["zamkniecie", "post-bmc"]

    zamkniecie = job(ZAMKNIECIE, "zamkniecie")
    assert ("    if: startsWith(github.head_ref, 'release/') && "
            "github.event.pull_request.head.repo.full_name == github.repository\n") in zamkniecie
    assert re.search(r"^    permissions:\n      contents: write\n      statuses: write\n    \w", zamkniecie, re.M)
    assert "fetch-depth: 0" in zamkniecie
    # kolejność kroków: nic nie idzie do origin przed strażnikiem i testami
    kolejnosc = [
        'zamkniecie-wersji.py przygotuj "$GALAZ"',
        'EXPECTED="${GALAZ_WERSJI#release/}"',
        "python -m pytest tests -q",
        "npx playwright test",
        'zamkniecie-wersji.py wypchnij "$GALAZ" "$DEVELOP" "$SCALENIE"',
        'gh api -X POST "repos/$GITHUB_REPOSITORY/statuses/$SCALENIE"',
    ]
    miejsca = [zamkniecie.find(fragment) for fragment in kolejnosc]
    assert -1 not in miejsca and miejsca == sorted(miejsca), dict(zip(kolejnosc, miejsca))
    # wszystko po przygotowaniu pomija gałąź, która ma już numer (wtedy tylko wpis w Notion)
    for k in kroki(zamkniecie)[3:]:
        if "Przyczyna w podsumowaniu" not in k:
            assert "if: steps.przygotowanie.outputs.zamknieta == 'nie'" in k, k
    # kontekst statusu to nazwa joba gotowości z ci.yml, czyli checku wymaganego na main
    assert f"-f context='{GOTOWOSC}'" in zamkniecie

    # tylko GITHUB_TOKEN: żadnego tokenu w checkoucie i żadnych sekretów poza dwoma Notion
    assert not re.search(r"^\s+token:", kod, re.M)
    assert set(re.findall(r"secrets\.(\w+)", kod)) == {"NOTION_TOKEN", "NOTION_CALENDAR_DATA_SOURCE_ID"}
    skrypt = tekst(".github/scripts/zamkniecie-wersji.py")
    assert "refs/heads/main" not in kod + skrypt
    assert '"push", "--atomic"' in skrypt
    assert 'f"{develop}:refs/heads/develop"' in skrypt and 'f"{merge}:refs/heads/{branch}"' in skrypt

    post = job(ZAMKNIECIE, "post-bmc")
    assert "    needs: zamkniecie\n" in post
    assert "uses: ./.github/workflows/post-bmc.yml" in post
    assert "version: ${{ needs.zamkniecie.outputs.wersja }}" in post
    assert "link: ${{ github.event.pull_request.html_url }}" in post
    assert "ref: ${{ github.head_ref }}" in post
    assert re.search(r"^    permissions:\n      contents: read$", post, re.M)


def test_zamkniecie_wersji_testuje_jak_ci():
    """Na wyniku scalenia biegną strażnik wersji i te same testy co w ci.yml: każda linia kroków
    jobów backend i frontend (akcje w tych samych wersjach, ich parametry i polecenia) stoi też
    w jobie zamknięcia. Nazwy i warunki kroków mogą być inne, a strażnik dostaje tu gałąź
    źródłową PR-a do main zamiast docelowej PR-a do release/X.Y.Z."""
    zamkniecie = job(ZAMKNIECIE, "zamkniecie")
    linie = {linia.strip().removeprefix("- ") for linia in zamkniecie.splitlines()}
    for nazwa in ("backend", "frontend"):
        for k in kroki(job(CI, nazwa))[1:]:
            for linia in k.splitlines():
                linia = linia.strip().removeprefix("- ")
                if linia and not linia.startswith(("name:", "id:", "if:", "GALAZ_WERSJI:")):
                    assert linia in linie, f"{nazwa}: {linia}"
    straznik = krok(zamkniecie, STRAZNIK_WERSJI)
    assert "          GALAZ_WERSJI: ${{ github.head_ref }}\n" in straznik
    assert skrypt_kroku(straznik) == skrypt_kroku(krok(job(CI, "backend"), STRAZNIK_WERSJI))


@pytest.mark.parametrize("plik", sorted((ROOT / ".github" / "workflows").glob("*.yml"))
                         + sorted((ROOT / ".github" / "scripts").glob("*")),
                         ids=lambda p: p.name)
def test_zaden_workflow_nie_zaklada_wpisu_merge_pr(plik):
    """Przypomnienie o dniu wydania („Merge PR”) Mysttic zakłada w kalendarzu sam
    (Mysttic/tunnelbox#40): żaden workflow ani skrypt go nie tworzy."""
    assert "Merge PR" not in bez_komentarzy(plik.read_text(encoding="utf-8-sig"))


def test_ci_kolejka_wersji():
    """Kolejka wersji (Mysttic/tunnelbox#39): testy biegną na każdym PR do develop i do
    release/X.Y.Z, z dowolnej gałęzi źródłowej, a na PR do main (z gałęzi wersji) biegnie tylko
    gotowość wydania (#40). Każdy inny job, także dodany później, ma w warunku
    github.base_ref != 'main'. Workflow startuje na PR do main mimo to: pominięty job raportuje
    wymaganemu checkowi sukces, a workflow, który nie wystartował, zostawia wymagane checki
    main na „Expected”. Warunek head_ref == 'develop' przepuściłby bez testów poprawki (fix/*)
    i scalenia w przód, więc gałąź źródłową sprawdza tylko gotowość wydania. Nazwy jobów są
    nazwami checków wymaganych w ochronie gałęzi: po zmianie nazwy wymagany check nigdy nie
    przychodzi i PR-a nie da się scalić."""
    kod = bez_komentarzy(CI)
    on = re.search(r"^on:\n(.*?)^\S", kod, re.M | re.S)
    assert on, "brak sekcji on: w ci.yml"
    pr = re.search(r"^  pull_request:\n    branches:\n((?:      - .*\n)+)", on.group(1), re.M)
    assert pr, "pull_request bez listy branches"
    galezie = [g.strip("'\"") for g in re.findall(r"^      - (.+)$", pr.group(1), re.M)]
    assert galezie == ["develop", "release/**", "main"]
    assert "paths" not in on.group(1) and "types" not in on.group(1)
    assert re.search(r"^  workflow_dispatch:\s*$", on.group(1), re.M)
    assert "head_ref" not in on.group(1) and "head.ref" not in on.group(1)
    for nazwa in joby(CI):
        if nazwa != "gotowosc":
            assert "head_ref" not in job(CI, nazwa) and "head.ref" not in job(CI, nazwa), nazwa
    for nazwa in ("backend", "frontend"):
        assert re.search(r"^    if: github\.event_name == 'workflow_dispatch' "
                         r"\|\| github\.base_ref != 'main'$", job(CI, nazwa), re.M), nazwa
    # na PR do main biegnie tylko gotowość wydania
    assert "gotowosc" in joby(CI)
    for nazwa in joby(CI):
        if nazwa != "gotowosc":
            assert re.search(r"^    if: .*github\.base_ref != 'main'$", job(CI, nazwa), re.M), nazwa
    assert re.search(r"^    if: github\.event_name == 'pull_request' && github\.base_ref == 'main'$",
                     job(CI, "gotowosc"), re.M)
    assert "name: Testy backendu (pytest)" in CI
    assert "name: Testy e2e (Playwright)" in CI
    assert "name: Konwencja commitów (commitlint)" in CI
    assert f"name: {GOTOWOSC}" in CI


STRAZNIK_WERSJI = "Numer wersji zgodny z gałęzią"
GOTOWOSC = "gotowość wydania"


def test_straznik_wersji_na_pr_do_release():
    """Strażnik wersji (#39): na PR do release/X.Y.Z numer w VERSION wyniku scalenia musi być
    równy X.Y.Z z nazwy gałęzi docelowej. Krok siedzi w jobie backendu, którego check i tak
    jest wymagany, przed instalacją zależności, więc zły numer pada od razu. Na PR do develop
    i przy ręcznym starcie (bez gałęzi docelowej) się pomija."""
    backend = job(CI, "backend")
    straznik = krok(backend, STRAZNIK_WERSJI)
    assert re.search(r"^        if: github\.event_name == 'pull_request' "
                     r"&& startsWith\(github\.base_ref, 'release/'\)$", straznik, re.M)
    assert "          GALAZ_WERSJI: ${{ github.base_ref }}\n" in straznik
    assert 'EXPECTED="${GALAZ_WERSJI#release/}"' in skrypt_kroku(straznik)
    kolejne = kroki(backend)
    assert kolejne.index(straznik) < next(i for i, k in enumerate(kolejne) if "setup-python" in k)


CHANGELOG_WERSJI = """# Changelog

## [3.3.0]

A short summary of the version.

### Added
- **Something new.**

## [3.2.0] - 2026-11-26

### Changed
- **Something older.**
"""


@pytest.mark.skipif(bash_posix() is None, reason="brak basha (na Windows: z Git for Windows)")
@pytest.mark.parametrize("galaz, wersja, changelog, przechodzi", [
    # PR develop -> release/3.3.0: develop niesie nowy numer i sekcję wersji
    pytest.param("release/3.3.0", "3.3.0\n", CHANGELOG_WERSJI, True, id="zamkniecie-wersji"),
    pytest.param("release/3.3.0", "3.2.0\n", CHANGELOG_WERSJI, False,
                 id="develop-bez-podniesionego-numeru"),
    pytest.param("release/3.3.1", "3.3.0\n", CHANGELOG_WERSJI, False, id="numer-niezgodny-z-galezia"),
    # fix/* -> release/3.3.0 zostawia numer gałęzi docelowej i dopisuje wpis do jej sekcji
    pytest.param("release/3.3.0", "3.3.0\r\n",
                 CHANGELOG_WERSJI.replace("- **Something new.**", "- **Something new.**\n- **A fix.**"),
                 True, id="poprawka-czekajacej-wersji"),
    # release/3.3.0 -> release/3.4.0: wynik scalenia ma numer i sekcję późniejszej wersji
    pytest.param("release/3.4.0", "3.4.0\n",
                 CHANGELOG_WERSJI.replace("## [3.3.0]", "## [3.4.0]\n\nNext.\n\n## [3.3.0]"),
                 True, id="scalenie-w-przod"),
    pytest.param("release/3.3.0", "3.3.0\n",
                 CHANGELOG_WERSJI.replace("## [3.3.0]", "## [3.3.0] - 2026-12-10"),
                 True, id="naglowek-z-data"),
    pytest.param("release/3.3.0", "3.3.0\n",
                 CHANGELOG_WERSJI.replace("## [3.3.0]", "## [3.3.0-rc.1]"),
                 False, id="brak-sekcji-wersji"),
    pytest.param("release/3.3.0", "3.3.0\n",
                 "# Changelog\n\n## [3.3.0]\n\n## [3.2.0] - 2026-11-26\n\n- **Older.**\n",
                 False, id="pusta-sekcja-wersji"),
    pytest.param("release/next", "3.3.0\n", CHANGELOG_WERSJI, False, id="galaz-bez-numeru"),
    # na PR do main gałąź źródłowa może być dowolna
    pytest.param("develop", "3.3.0\n", CHANGELOG_WERSJI, False, id="develop"),
    pytest.param("3.3.0", "3.3.0\n", CHANGELOG_WERSJI, False, id="numer-bez-release"),
    pytest.param("hotfix/release/3.3.0", "3.3.0\n", CHANGELOG_WERSJI, False, id="release-w-srodku-nazwy"),
])
def test_straznik_wersji_na_sucho(tmp_path, galaz, wersja, changelog, przechodzi):
    """Krok strażnika z ci.yml uruchomiony tak jak na runnerze: w katalogu z VERSION
    i CHANGELOG.md wyniku scalenia, z gałęzią wersji w GALAZ_WERSJI (docelową PR-a do
    release/X.Y.Z, źródłową PR-a do main)."""
    skrypt = tmp_path / "straznik.sh"
    skrypt.write_text(skrypt_kroku(krok(job(CI, "backend"), STRAZNIK_WERSJI)),
                      encoding="utf-8", newline="\n")
    (tmp_path / "VERSION").write_text(wersja, encoding="utf-8", newline="")
    (tmp_path / "CHANGELOG.md").write_text(changelog, encoding="utf-8", newline="")
    podsumowanie = tmp_path / "podsumowanie.md"
    wynik = subprocess.run([bash_posix(), str(skrypt)], cwd=tmp_path, capture_output=True,
                           text=True, encoding="utf-8",
                           env={**os.environ, "GALAZ_WERSJI": galaz,
                                "GITHUB_STEP_SUMMARY": str(podsumowanie)})
    if przechodzi:
        assert wynik.returncode == 0, wynik.stdout + wynik.stderr
        assert galaz in podsumowanie.read_text(encoding="utf-8")
    else:
        assert wynik.returncode != 0
        assert "::error" in wynik.stdout, wynik.stdout + wynik.stderr


def test_gotowosc_wydania_na_pr_do_main():
    """Na PR do main biegnie tylko gotowość wydania (Mysttic/tunnelbox#40): gałąź źródłowa
    z tego repozytorium i strażnik wersji dla niej, ten sam co w jobie backend. Nazwa joba to
    kontekst zielonego statusu, który stawia zamknięcie wersji: inna nazwa zostawiłaby
    wymagany check main bez wyniku."""
    gotowosc = job(CI, "gotowosc")
    assert re.search(rf"^    name: {GOTOWOSC}$", gotowosc, re.M)
    assert f"-f context='{GOTOWOSC}'" in job(ZAMKNIECIE, "zamkniecie")
    assert [re.search(r"^      - (?:name|uses): (.+)$", k, re.M).group(1) for k in kroki(gotowosc)[1:]] == [
        "actions/checkout@v4", "Gałąź wersji z tego repozytorium", STRAZNIK_WERSJI]
    repozytorium = krok(gotowosc, "Gałąź wersji z tego repozytorium")
    assert "REPOZYTORIUM_GALEZI: ${{ github.event.pull_request.head.repo.full_name }}" in repozytorium
    straznik = krok(gotowosc, STRAZNIK_WERSJI)
    assert "          GALAZ_WERSJI: ${{ github.head_ref }}\n" in straznik
    assert "if:" not in repozytorium + straznik
    assert skrypt_kroku(straznik) == skrypt_kroku(krok(job(CI, "backend"), STRAZNIK_WERSJI))


CHANGELOG_PRZED_ZAMKNIECIEM = "# Changelog\n\n## [3.2.0] - 2026-11-26\n\n### Changed\n- **Something older.**\n"


@pytest.mark.skipif(bash_posix() is None, reason="brak basha (na Windows: z Git for Windows)")
@pytest.mark.parametrize("glowa, repozytorium, wersja, changelog, przechodzi", [
    # przy otwarciu PR-a gałąź wersji ma numer i changelog z main (pusty commit otwierający)
    pytest.param("release/3.3.0", REPO, "3.2.0\n", CHANGELOG_PRZED_ZAMKNIECIEM, False, id="przed-zamknieciem"),
    pytest.param("release/3.3.0", REPO, "3.3.0\n", CHANGELOG_WERSJI, True, id="po-zamknieciu"),
    pytest.param("develop", REPO, "3.3.0\n", CHANGELOG_WERSJI, False, id="z-develop"),
    pytest.param("release/3.3.0", "ktos/tunnelbox", "3.3.0\n", CHANGELOG_WERSJI, False, id="z-forka"),
])
def test_gotowosc_wydania_na_sucho(tmp_path, glowa, repozytorium, wersja, changelog, przechodzi):
    """Kroki joba gotowości po kolei, jak na runnerze, na VERSION i CHANGELOG.md wyniku
    scalenia: check jest czerwony, dopóki gałąź wersji nie ma swojego numeru, a także dla PR-a
    do main z innej gałęzi albo z forka."""
    (tmp_path / "VERSION").write_text(wersja, encoding="utf-8", newline="")
    (tmp_path / "CHANGELOG.md").write_text(changelog, encoding="utf-8", newline="")
    env = {**os.environ, "GITHUB_REPOSITORY": REPO, "REPOZYTORIUM_GALEZI": repozytorium,
           "GALAZ_WERSJI": glowa, "GITHUB_STEP_SUMMARY": str(tmp_path / "podsumowanie.md")}
    skrypt = tmp_path / "krok.sh"
    for nazwa in ("Gałąź wersji z tego repozytorium", STRAZNIK_WERSJI):
        skrypt.write_text(skrypt_kroku(krok(job(CI, "gotowosc"), nazwa)), encoding="utf-8", newline="\n")
        wynik = subprocess.run([bash_posix(), str(skrypt)], cwd=tmp_path, capture_output=True,
                               text=True, encoding="utf-8", env=env)
        if wynik.returncode != 0:
            assert "::error" in wynik.stdout, wynik.stdout + wynik.stderr
            break
    assert (wynik.returncode == 0) == przechodzi, wynik.stdout + wynik.stderr


def test_ci_sprawdza_konwencje_commitow():
    """commitlint czyta git log base..head: przy domyślnym płytkim checkoucie nie znajdzie
    commita bazowego i padnie na każdym PR. Bez pliku konfiguracji nie ma żadnych reguł,
    a różne wersje cli i config-conventional potrafią się ze sobą nie dogadać."""
    commits = job(CI, "commits")
    assert "if: github.event_name == 'pull_request' && github.base_ref != 'main'" in commits
    assert "fetch-depth: 0" in commits
    assert 'npx commitlint --from "${{ github.event.pull_request.base.sha }}"' in commits
    wersje = re.findall(r"@commitlint/(?:cli|config-conventional)@(\S+)", commits)
    assert len(wersje) == 2 and len(set(wersje)) == 1, f"wersje commitlint: {wersje}"

    config = tekst(".commitlintrc.cjs")
    assert 'extends: ["@commitlint/config-conventional"]' in config
    # commitlint bierze pierwszy znaleziony plik, a te stoją na jego liście przed .cjs
    for nazwa in ("package.yaml", ".commitlintrc", ".commitlintrc.json", ".commitlintrc.yaml",
                  ".commitlintrc.yml", ".commitlintrc.js"):
        assert not (ROOT / nazwa).exists(), f"{nazwa} przesłoniłby .commitlintrc.cjs"


TEST_DYMNY = "tests/kontener/test-dymny.sh"


def tablica_basha(skrypt: str, nazwa: str) -> list[str]:
    """Elementy tablicy basha zapisanej w jednej linii: NAZWA=(a b c)."""
    m = re.search(rf"^{re.escape(nazwa)}=\(([^)]*)\)$", skrypt, re.M)
    assert m, f"brak tablicy {nazwa}"
    return m.group(1).split()


def test_ci_buduje_obraz_amd64_i_testuje_kontener():
    """pytest i e2e biegną bez obrazu, więc program, którego brakuje w obrazie, albo panel,
    który w kontenerze nie wstaje, wyszedłby dopiero u użytkowników. Dlatego job obraz buduje
    obraz z Dockerfile i uruchamia na nim test dymny (Mysttic/tunnelbox#20). Na PR wystarczy
    linux/amd64, bez QEMU: arm64 i arm/v7 buduje wydanie. Akcje Dockera są w tych samych
    wersjach co w release.yml, a cache w tym samym zakresie co job release, żeby PR brał
    warstwy z ostatniego wydania."""
    obraz = job(CI, "obraz")
    assert re.search(r"^    name: Test dymny obrazu \(amd64\)$", obraz, re.M)
    assert "docker/setup-qemu-action" not in obraz
    akcje = re.findall(r"uses: (docker/[\w-]+)@(\S+)", obraz)
    assert {a for a, _ in akcje} == {"docker/setup-buildx-action", "docker/build-push-action"}
    for akcja, wersja in akcje:
        assert set(re.findall(rf"uses: {re.escape(akcja)}@(\S+)", WORKFLOW)) == {wersja}, akcja

    budowa = krok(obraz, "Zbuduj obraz linux/amd64 (z cache warstw)")
    for linia in ("context: .", "platforms: linux/amd64", "load: true", "tags: tunnelbox:ci",
                  "cache-from: type=gha", "cache-to: type=gha,mode=max"):
        assert re.search(rf"^          {re.escape(linia)}$", budowa, re.M), linia
    assert "push:" not in budowa
    # domyślny zakres cache, ten sam co w jobie release (images ma własny, scope=images)
    release = job(WORKFLOW, "release")
    assert re.search(r"^          cache-from: type=gha$", release, re.M)
    assert re.search(r"^          cache-to: type=gha,mode=max$", release, re.M)

    test = krok(obraz, "Test dymny kontenera")
    assert f"run: bash {TEST_DYMNY} tunnelbox:ci" in test
    assert kroki(obraz).index(budowa) < kroki(obraz).index(test)
    assert (ROOT / TEST_DYMNY).is_file()


def test_test_dymny_sprawdza_programy_z_kodu():
    """Test dymny sprawdza w obrazie programy, które panel uruchamia z PATH
    (app/connections.py, app/ipsec.py), pppd, którego uruchamia openfortivpn, i programy
    strongSwana, które app/ipsec.py woła po pełnej ścieżce. Program dopisany w kodzie, a nie
    w Dockerfile, wyszedłby dopiero przy pierwszym połączeniu u użytkownika, więc listy
    w skrypcie muszą nadążać za kodem."""
    import ipsec

    wywolania = (
        r'\[\s*"([a-z][\w-]*)",',                   # ["ip", "netns", ...], ["socat", ...]
        r'"exec",\s*[\w.]+,\s*"([a-z][\w-]*)"',     # ip netns exec <ns> <program>
        r'"-eL",\s*"([a-z][\w-]*)"',                # stdbuf -oL -eL <program>
    )
    kod = [bez_komentarzy(tekst(plik)) for plik in ("app/connections.py", "app/ipsec.py")]
    programy = set()
    for wzor in wywolania:
        trafione = {program for tresc in kod for program in re.findall(wzor, tresc)}
        # wzorzec, który przestał trafiać (inny zapis wywołań), nie sprawdzałby niczego
        assert trafione, wzor
        programy |= trafione

    skrypt = tekst(TEST_DYMNY)
    brakujace = (programy | {"pppd"}) - set(tablica_basha(skrypt, "NARZEDZIA"))
    assert not brakujace, f"{TEST_DYMNY} nie sprawdza: {sorted(brakujace)}"
    assert {ipsec.CHARON_BIN, ipsec.SWANCTL_BIN} <= set(tablica_basha(skrypt, "PLIKI_IPSEC"))


def test_ci_tunel_ipsec_na_obrazie_z_joba_obraz():
    """Test prawdziwego tunelu IPsec (Mysttic/tunnelbox#23) potrzebuje tego samego obrazu co
    test dymny. Job ipsec czeka na job obraz i buduje obraz krokiem identycznym z tamtym, więc
    wszystkie warstwy przychodzą z cache, który job obraz właśnie zapisał, a nie z drugiej
    budowy od zera. Obraz ma nazwę, której szuka tests/ipsec/compose.yml, więc compose go
    nie buduje ani nie pobiera."""
    tunel = job(CI, "ipsec")
    assert re.search(r"^    name: Tunel IPsec \(strongSwan\)$", tunel, re.M)
    assert re.search(r"^    needs: obraz$", tunel, re.M)
    nazwa = "Zbuduj obraz linux/amd64 (z cache warstw)"
    assert krok(tunel, nazwa) == krok(job(CI, "obraz"), nazwa)
    assert re.search(r"^    image: tunnelbox:ci$", tekst("tests/ipsec/compose.yml"), re.M)
    # job budowy i testu: obraz przed kontenerami, kontenery przed testem, logi po błędzie
    nazwy = [m.group(1) for k in kroki(tunel)
             if (m := re.search(r"^      - name: (.+)$", k, re.M))]
    assert nazwy.index(nazwa) < nazwy.index("Uruchom bramę, serwer i Tunnelboxa") \
        < nazwy.index("Test tunelu IPsec") < nazwy.index("Logi kontenerów i stan tunelu (po błędzie)")
    assert "        if: failure()\n" in krok(tunel, "Logi kontenerów i stan tunelu (po błędzie)")
    assert "        if: always()\n" in krok(tunel, "Zatrzymaj kontenery")


def test_ci_sprawdza_skrypty_powershell_i_sh():
    """Skrypty PowerShell i sh uruchamiają się u użytkowników i w obrazie, a pytest ich nie
    wykonuje (Mysttic/tunnelbox#21). Job powershell biegnie w Windows PowerShell 5.1, tym samym
    co u użytkowników: parser i PSScriptAnalyzer z ustawieniami z repozytorium dla każdego
    pliku .ps1 śledzonego przez git oraz testy helpera aktualizacji i wpisu „Post BMC” na
    atrapach API. Job skrypty-linux puszcza shellcheck na każdym pliku .sh i test „Post BMC”
    w pwsh, w którym post-bmc.ps1 biegnie w post-bmc.yml."""
    windows = job(CI, "powershell")
    assert re.search(r"^    runs-on: windows-latest$", windows, re.M)
    assert re.search(r"^    defaults:\n      run:\n        shell: powershell$", windows, re.M)
    for polecenie in (r".\.github\scripts\analiza-ps1.ps1", r".\packaging\update-launcher-test.ps1",
                      r".\.github\scripts\post-bmc-test.ps1", r".\packaging\fast-rdp-setup-test.ps1"):
        assert re.search(rf"^          {re.escape(polecenie)}$", windows, re.M), polecenie
    analiza = tekst(".github/scripts/analiza-ps1.ps1")
    assert "git -C $root ls-files '*.ps1'" in analiza
    assert "[System.Management.Automation.Language.Parser]::ParseFile(" in analiza
    assert "Invoke-ScriptAnalyzer -Path $path -Settings $settings" in analiza
    assert "Join-Path $root 'PSScriptAnalyzerSettings.psd1'" in analiza
    ustawienia = (ROOT / "PSScriptAnalyzerSettings.psd1").read_text(encoding="utf-8-sig")
    assert "IncludeRules = @(" in ustawienia, "zestaw reguł ma być stały"

    linux = job(CI, "skrypty-linux")
    assert re.search(r"^    runs-on: ubuntu-latest$", linux, re.M)
    assert re.search(r"^          git ls-files -z '\*\.sh' \| xargs -0 shellcheck$", linux, re.M)
    post_bmc = krok(linux, "Test wpisu Post BMC w pwsh (post-bmc-test.ps1)")
    assert "        shell: pwsh\n" in post_bmc
    assert "        run: ./.github/scripts/post-bmc-test.ps1" in post_bmc


@pytest.mark.skipif(shutil.which("node") is None, reason="brak Node.js")
def test_commitlint_pomija_tylko_pusty_commit_otwierajacy():
    """Pusty commit otwierający gałąź wersji („Release X.Y.Z”, CONTRIBUTING.md, Release
    rules, zasada 3) nie jest w Conventional Commits, a PR-y scalające w przód (zasady 9 i 10)
    wnoszą go do zakresu, który commitlint sprawdza. Konfiguracja pomija dokładnie tę
    wiadomość: wszystko, co tylko ją przypomina, przechodzi pełne reguły."""
    wiadomosci = {
        "Release 3.3.0": True,
        "Release 3.3.0\n": True,
        "Release 10.0.12\n\n": True,
        "Release 3.3.0: notes": False,
        "Release 3.3": False,
        "release 3.3.0": False,
        "Release 3.3.0\n\nA body.": False,
        "feat: Release 3.3.0": False,
    }
    kod = ("const c = require(process.argv[1]);"
           "const m = JSON.parse(process.argv[2]);"
           "process.stdout.write(JSON.stringify(m.map(t => c.ignores.some(f => f(t)))));")
    wynik = subprocess.run(["node", "-e", kod, str(ROOT / ".commitlintrc.cjs"),
                            json.dumps(list(wiadomosci))],
                           capture_output=True, text=True, encoding="utf-8", check=True)
    assert json.loads(wynik.stdout) == list(wiadomosci.values())
