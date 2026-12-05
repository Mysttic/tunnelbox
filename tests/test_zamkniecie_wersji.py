"""Skrypt zamknięcia wersji (.github/scripts/zamkniecie-wersji.py) na lokalnych repozytoriach git.

GitHuba udaje nagie repozytorium origin z gałęziami main, develop i release/X.Y.Z, autor scala
do nich zmiany z własnego klonu, a bieg workflow to drugi klon na gałęzi wersji, jak po
actions/checkout z fetch-depth: 0. Przypadki z Mysttic/tunnelbox#40: nowa wersja, develop
z numerem, gałąź wersji z numerem (tylko wpis w Notion), pusty albo brakujący ## [Unreleased],
konflikt scalenia oraz develop albo gałąź wersji przesunięte w trakcie biegu. Błąd przed
pushem nie zmienia niczego w origin, a push --atomic zmienia obie gałęzie albo żadnej.
"""

import os
import pathlib
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

import pytest

ROOT = pathlib.Path(__file__).parent.parent
SKRYPT = ROOT / ".github" / "scripts" / "zamkniecie-wersji.py"

CHANGELOG_WYDANY = (
    "# Changelog\n"
    "\n"
    "Every notable change to the test project.\n"
    "\n"
    "## [3.2.0] - 2026-11-26\n"
    "\n"
    "A maintenance release.\n"
    "\n"
    "### Changed\n"
    "- **Dependencies are up to date.**\n"
)
NIEWYDANE = (
    "## [Unreleased]\n"
    "\n"
    "Tunnels reconnect on their own.\n"
    "\n"
    "### Added\n"
    "- **A dropped tunnel reconnects.**\n"
    "\n"
)
BOT = "github-actions[bot]"


def changelog(sekcja: str = NIEWYDANE) -> str:
    """CHANGELOG.md z sekcją nad częścią wydanej wersji 3.2.0."""
    return CHANGELOG_WYDANY.replace("## [3.2.0]", sekcja + "## [3.2.0]", 1)


def zapisz(sciezka: pathlib.Path, tekst: str):
    with open(sciezka, "w", encoding="utf-8", newline="") as plik:
        plik.write(tekst)


def czytaj(sciezka: pathlib.Path) -> str:
    if not sciezka.exists():
        return ""
    with open(sciezka, encoding="utf-8", newline="") as plik:
        return plik.read()


@dataclass
class Bieg:
    kod: int
    log: str
    wyjscia: dict
    podsumowanie: str


class Repozytoria:
    """origin udaje GitHuba, klon autora scala do niego PR-y, a klon biegu to checkout workflow."""

    def __init__(self, katalog: pathlib.Path, nowe: bool = True):
        self.katalog = katalog
        self.biegi = 0
        globalny = katalog / "gitconfig"
        # bez konfiguracji użytkownika i systemu (podpisywanie commitów, autocrlf) i bez zmiennych
        # GIT_* oraz GITHUB_* z zewnątrz: w Actions skrypt pisałby do plików prawdziwego joba
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
        self.env.update(GIT_CONFIG_GLOBAL=str(globalny), GIT_CONFIG_NOSYSTEM="1")
        self.origin = katalog / "origin.git"
        self.autor = katalog / "autor"
        self.bieg = katalog / "bieg"
        if not nowe:
            return
        zapisz(globalny, "")
        self.git(katalog, "init", "--quiet", "--bare", "--initial-branch=main", str(self.origin))
        self.git(katalog, "init", "--quiet", "--initial-branch=main", str(self.autor))
        self.git(self.autor, "config", "user.name", "Autor")
        self.git(self.autor, "config", "user.email", "autor@example.com")
        self.git(self.autor, "remote", "add", "origin", str(self.origin))

    def git(self, katalog, *argumenty) -> str:
        wynik = subprocess.run(["git", *argumenty], cwd=katalog, env=self.env, capture_output=True)
        assert wynik.returncode == 0, wynik.stderr.decode("utf-8", "replace")
        return wynik.stdout.decode("utf-8").strip()

    def commit(self, galaz: str, pliki: dict, wiadomosc: str, od: str = "") -> str:
        """Commit na gałęzi autora (nowej, gdy podano od), od razu w origin; zwraca jego skrót."""
        if od:
            self.git(self.autor, "checkout", "--quiet", "-B", galaz, od)
        elif self.git(self.autor, "symbolic-ref", "--short", "HEAD") != galaz:
            self.git(self.autor, "checkout", "--quiet", galaz)
        for nazwa, tresc in pliki.items():
            zapisz(self.autor / nazwa, tresc)
        self.git(self.autor, "add", "--all")
        self.git(self.autor, "commit", "--quiet", "--allow-empty", "-m", wiadomosc)
        self.git(self.autor, "push", "--quiet", "origin", galaz)
        return self.git(self.autor, "rev-parse", "HEAD")

    def klon_biegu(self, galaz: str):
        """Checkout gałęzi wersji z pełną historią i tożsamością bota, jak w workflow."""
        self.git(self.katalog, "clone", "--quiet", str(self.origin), str(self.bieg))
        self.git(self.bieg, "checkout", "--quiet", galaz)
        self.git(self.bieg, "config", "user.name", BOT)
        self.git(self.bieg, "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")

    def uruchom(self, *argumenty) -> Bieg:
        """Krok skryptu w klonie biegu, z plikami wyników i podsumowania jak w GitHub Actions."""
        self.biegi += 1
        wyjscie = self.katalog / f"wyjscie-{self.biegi}.txt"
        podsumowanie = self.katalog / f"podsumowanie-{self.biegi}.md"
        env = dict(self.env, GITHUB_OUTPUT=str(wyjscie), GITHUB_STEP_SUMMARY=str(podsumowanie))
        wynik = subprocess.run([sys.executable, str(SKRYPT), *argumenty], cwd=self.bieg, env=env,
                               capture_output=True)
        wyjscia = dict(linia.split("=", 1) for linia in czytaj(wyjscie).splitlines())
        log = (wynik.stdout + wynik.stderr).decode("utf-8", "replace")
        return Bieg(wynik.returncode, log, wyjscia, czytaj(podsumowanie))

    def stan(self) -> dict:
        """Gałęzie w origin: nazwa → commit."""
        lista = self.git(self.origin, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads")
        return dict(linia.split(" ") for linia in lista.splitlines())

    def plik(self, commit: str, sciezka: str) -> str:
        wynik = subprocess.run(["git", "show", f"{commit}:{sciezka}"], cwd=self.bieg, env=self.env,
                               capture_output=True, check=True)
        return wynik.stdout.decode("utf-8")

    def rodzice(self, commit: str) -> list:
        return self.git(self.bieg, "rev-list", "--parents", "-n", "1", commit).split()[1:]

    def zmienione(self, commit: str) -> list:
        return sorted(self.git(self.bieg, "diff-tree", "--no-commit-id", "--name-only", "-r", commit).split())

    def opis(self, commit: str, format_: str = "%s") -> str:
        return self.git(self.bieg, "log", "-1", f"--format={format_}", commit)

    def glowa_biegu(self) -> str:
        return self.git(self.bieg, "rev-parse", "HEAD")

    def czysty_bieg(self) -> bool:
        return self.git(self.bieg, "status", "--porcelain") == ""


@pytest.fixture(scope="module")
def baza(tmp_path_factory) -> pathlib.Path:
    """Wydana 3.2.0 na main, następna wersja pod ## [Unreleased] na develop i release/3.3.0 z main
    z pustym commitem otwierającym (CONTRIBUTING.md, zasada 3, kroki 3 i 4). Powstaje raz na
    moduł, bo każde polecenie git to osobny proces; test dostaje kopię."""
    r = Repozytoria(tmp_path_factory.mktemp("baza"))
    r.commit("main", {"VERSION": "3.2.0\n", "CHANGELOG.md": changelog(""), "app.txt": "jeden\ndwa\ntrzy\n"},
             "feat: wersja 3.2.0")
    r.commit("develop", {"CHANGELOG.md": changelog(), "app.txt": "jeden\ndwa\ntrzy\ncztery\n"},
             "feat: tunel wraca sam", od="main")
    r.commit("release/3.3.0", {}, "Release 3.3.0", od="main")
    return r.katalog


@pytest.fixture
def repo(baza, tmp_path) -> Repozytoria:
    shutil.copytree(baza, tmp_path / "repo")
    r = Repozytoria(tmp_path / "repo", nowe=False)
    r.git(r.autor, "remote", "set-url", "origin", str(r.origin))
    return r


def test_nowa_wersja_numer_na_develop_i_scalenie_na_galezi_wersji(repo):
    przed = repo.stan()
    repo.klon_biegu("release/3.3.0")

    bieg = repo.uruchom("przygotuj", "release/3.3.0")
    assert bieg.kod == 0, bieg.log
    assert repo.stan() == przed, "przygotowanie niczego nie wypycha"
    assert bieg.wyjscia["wersja"] == "3.3.0" and bieg.wyjscia["zamknieta"] == "nie"
    numer, scalenie = bieg.wyjscia["develop"], bieg.wyjscia["scalenie"]

    # jeden commit numeru na wierzchu develop: VERSION i nagłówek sekcji, bez daty, nic więcej
    assert repo.rodzice(numer) == [przed["develop"]]
    assert repo.zmienione(numer) == ["CHANGELOG.md", "VERSION"]
    assert repo.opis(numer) == "chore(release): wersja 3.3.0"
    assert repo.opis(numer, "%an") == BOT
    assert repo.plik(numer, "VERSION") == "3.3.0\n"
    assert repo.plik(numer, "CHANGELOG.md") == changelog(NIEWYDANE.replace("## [Unreleased]", "## [3.3.0]"))
    assert re.search(r"^## \[3\.3\.0\]$", repo.plik(numer, "CHANGELOG.md"), re.M)

    # scalenie gałęzi wersji z commitem numeru, czyli z całym develop; na nim biegną testy
    assert repo.rodzice(scalenie) == [przed["release/3.3.0"], numer]
    assert repo.opis(scalenie) == "Merge branch 'develop' into release/3.3.0"
    assert repo.glowa_biegu() == scalenie and repo.czysty_bieg()
    assert czytaj(repo.bieg / "VERSION") == "3.3.0\n"
    assert czytaj(repo.bieg / "app.txt") == "jeden\ndwa\ntrzy\ncztery\n"

    push = repo.uruchom("wypchnij", "release/3.3.0", numer, scalenie)
    assert push.kod == 0, push.log
    assert repo.stan() == {"main": przed["main"], "develop": numer, "release/3.3.0": scalenie}
    assert numer in bieg.podsumowanie and scalenie in bieg.podsumowanie
    assert "Wypchnięte jednym pushem" in push.podsumowanie


def test_develop_z_numerem_bez_drugiego_commitu_numeru(repo):
    gotowy = changelog(NIEWYDANE.replace("## [Unreleased]", "## [3.3.0]"))
    tip = repo.commit("develop", {"VERSION": "3.3.0\n", "CHANGELOG.md": gotowy}, "chore(release): wersja 3.3.0")
    przed = repo.stan()
    repo.klon_biegu("release/3.3.0")

    bieg = repo.uruchom("przygotuj", "release/3.3.0")
    assert bieg.kod == 0, bieg.log
    assert bieg.wyjscia["develop"] == tip, "develop idzie do gałęzi wersji, jaki jest"
    assert "commitu numeru nie ma" in bieg.podsumowanie
    scalenie = bieg.wyjscia["scalenie"]
    assert repo.rodzice(scalenie) == [przed["release/3.3.0"], tip]

    push = repo.uruchom("wypchnij", "release/3.3.0", tip, scalenie)
    assert push.kod == 0, push.log
    assert repo.stan() == dict(przed, **{"release/3.3.0": scalenie})


def test_galaz_wersji_z_numerem_zostaje_bez_zmian(repo):
    """Poprawka produkcji (zasada 10) przychodzi z własnym numerem: workflow robi tylko wpis w Notion."""
    poprawka = changelog("## [3.2.1]\n\nA fix.\n\n### Fixed\n- **The panel starts.**\n\n")
    tip = repo.commit("release/3.2.1", {"VERSION": "3.2.1\n", "CHANGELOG.md": poprawka}, "fix: panel startuje",
                      od="main")
    przed = repo.stan()
    repo.klon_biegu("release/3.2.1")

    bieg = repo.uruchom("przygotuj", "release/3.2.1")
    assert bieg.kod == 0, bieg.log
    assert bieg.wyjscia == {"wersja": "3.2.1", "zamknieta": "tak"}
    assert "tylko wpis" in bieg.podsumowanie
    assert repo.stan() == przed
    assert repo.glowa_biegu() == tip and repo.czysty_bieg()


@pytest.mark.parametrize("sekcja", [
    "## [Unreleased]\n\n",
    "## [Unreleased]\n\n### Added\n\n### Fixed\n\n",
    "",
], ids=["pusta", "same-naglowki", "brak"])
def test_pusty_albo_brakujacy_unreleased_niczego_nie_wypycha(repo, sekcja):
    repo.commit("develop", {"CHANGELOG.md": changelog(sekcja)}, "docs: changelog")
    przed = repo.stan()
    repo.klon_biegu("release/3.3.0")

    bieg = repo.uruchom("przygotuj", "release/3.3.0")
    assert bieg.kod == 1
    assert "nie ma czego wydać" in bieg.podsumowanie and "nic nie trafiło do origin" in bieg.podsumowanie
    assert "::error::" in bieg.log
    assert "scalenie" not in bieg.wyjscia
    assert repo.stan() == przed
    assert repo.glowa_biegu() == przed["release/3.3.0"] and repo.czysty_bieg()


def test_konflikt_scalenia_niczego_nie_wypycha(repo):
    """Poprawka na gałęzi wersji (zasada 9) bez scalenia w przód do develop."""
    repo.commit("release/3.3.0", {"app.txt": "jeden\ndwa poprawione na gałęzi wersji\ntrzy\n"}, "fix: dwa")
    repo.commit("develop", {"app.txt": "jeden\ndwa zmienione na develop\ntrzy\ncztery\n"}, "feat: dwa")
    przed = repo.stan()
    repo.klon_biegu("release/3.3.0")

    bieg = repo.uruchom("przygotuj", "release/3.3.0")
    assert bieg.kod == 1
    assert "konflikty (app.txt)" in bieg.podsumowanie and "zasady 9 albo 10" in bieg.podsumowanie
    assert "scalenie" not in bieg.wyjscia
    assert repo.stan() == przed
    assert repo.glowa_biegu() == przed["release/3.3.0"] and repo.czysty_bieg()


def test_develop_przesuniety_w_trakcie_biegu(repo):
    repo.klon_biegu("release/3.3.0")
    bieg = repo.uruchom("przygotuj", "release/3.3.0")
    assert bieg.kod == 0, bieg.log

    # w trakcie testów ktoś scala do develop pracę następnej wersji
    przed = repo.stan()
    nowy = repo.commit("develop", {"app.txt": "jeden\ndwa\ntrzy\ncztery\npięć\n"}, "feat: następna wersja")

    push = repo.uruchom("wypchnij", "release/3.3.0", bieg.wyjscia["develop"], bieg.wyjscia["scalenie"])
    assert push.kod == 1
    assert "w trakcie biegu" in push.podsumowanie
    assert repo.stan() == dict(przed, develop=nowy), "push --atomic nie zmienia żadnej gałęzi"


def test_galaz_wersji_przesunieta_w_trakcie_biegu(repo):
    """Commit numeru dałby się dopisać do develop, ale push --atomic nie zmienia go bez gałęzi wersji."""
    repo.klon_biegu("release/3.3.0")
    bieg = repo.uruchom("przygotuj", "release/3.3.0")
    assert bieg.kod == 0, bieg.log

    przed = repo.stan()
    nowy = repo.commit("release/3.3.0", {"poprawka.txt": "poprawka\n"}, "fix: poprawka wersji")

    push = repo.uruchom("wypchnij", "release/3.3.0", bieg.wyjscia["develop"], bieg.wyjscia["scalenie"])
    assert push.kod == 1
    assert "w trakcie biegu" in push.podsumowanie
    assert repo.stan() == dict(przed, **{"release/3.3.0": nowy})


def test_push_bez_uprawnienia_workflows(repo):
    """GitHub odrzuca push tokenem GITHUB_TOKEN, gdy wersja zmienia .github/workflows: nic się nie
    zmienia, a podsumowanie mówi, że tę wersję zamyka się ręcznie. Odmowę udaje hook origin."""
    hook = repo.origin / "hooks" / "pre-receive"
    zapisz(hook, "#!/bin/sh\necho \"refusing to allow a GitHub App to create or update workflow "
                 "'.github/workflows/ci.yml' without 'workflows' permission\" >&2\nexit 1\n")
    os.chmod(hook, 0o755)
    repo.klon_biegu("release/3.3.0")
    bieg = repo.uruchom("przygotuj", "release/3.3.0")
    assert bieg.kod == 0, bieg.log
    przed = repo.stan()

    push = repo.uruchom("wypchnij", "release/3.3.0", bieg.wyjscia["develop"], bieg.wyjscia["scalenie"])
    assert push.kod == 1
    assert "uprawnienia workflows" in push.podsumowanie and "„By hand”" in push.podsumowanie
    assert repo.stan() == przed


def test_develop_z_wyzszym_numerem(repo):
    repo.commit("develop", {"VERSION": "3.4.0\n"}, "chore(release): wersja 3.4.0")
    przed = repo.stan()
    repo.klon_biegu("release/3.3.0")

    bieg = repo.uruchom("przygotuj", "release/3.3.0")
    assert bieg.kod == 1
    assert "develop ma numer 3.4.0, wyższy niż 3.3.0" in bieg.podsumowanie
    assert repo.stan() == przed


def test_sekcja_wersji_na_develop_przy_starym_numerze(repo):
    repo.commit("develop", {"CHANGELOG.md": changelog(NIEWYDANE + "## [3.3.0]\n\nOld text.\n\n")}, "docs: changelog")
    repo.klon_biegu("release/3.3.0")

    bieg = repo.uruchom("przygotuj", "release/3.3.0")
    assert bieg.kod == 1
    assert "ma już sekcję ## [3.3.0]" in bieg.podsumowanie


@pytest.mark.parametrize("galaz", ["develop", "release/3.3", "release/v3.3.0", "feature/release/3.3.0"])
def test_przygotowanie_tylko_na_galezi_wersji(repo, galaz):
    repo.klon_biegu("release/3.3.0")
    bieg = repo.uruchom("przygotuj", galaz)
    assert bieg.kod == 1
    assert "release/X.Y.Z" in bieg.podsumowanie
    assert repo.czysty_bieg()


def test_przygotowanie_na_brudnym_katalogu_roboczym(repo):
    repo.klon_biegu("release/3.3.0")
    zapisz(repo.bieg / "app.txt", "zmiana spoza zamknięcia\n")
    bieg = repo.uruchom("przygotuj", "release/3.3.0")
    assert bieg.kod == 1
    assert "nie jest czysty" in bieg.podsumowanie

