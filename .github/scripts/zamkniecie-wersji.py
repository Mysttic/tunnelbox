#!/usr/bin/env python3
"""Zamknięcie wersji przy otwarciu PR-a z release/X.Y.Z do main (Mysttic/tunnelbox#40).

Workflow .github/workflows/zamkniecie-wersji.yml woła ten skrypt w dwóch krokach, a między nimi
biegną strażnik wersji i testy z ci.yml:

przygotuj release/X.Y.Z
    Na wierzchu origin/develop powstaje commit numeru: VERSION dostaje X.Y.Z, a nagłówek
    „## [Unreleased]” w CHANGELOG.md staje się „## [X.Y.Z]”, bez daty, bo dzień wydania należy
    do Mysttic. Potem scalenie tego commitu (czyli całego develop z numerem) do gałęzi wersji
    w katalogu roboczym, na którym biegną testy. Nic nie idzie do origin. Gdy develop ma już
    numer X.Y.Z, commitu numeru nie ma, a do gałęzi wersji idzie develop, jaki jest. Gdy VERSION
    na gałęzi wersji ma już X.Y.Z (poprawka produkcji albo drugi PR po nieudanym wydaniu),
    skrypt niczego nie zmienia, a workflow robi tylko wpis „Post BMC” w Notion.
wypchnij release/X.Y.Z DEVELOP SCALENIE
    Jeden git push --atomic: develop na commit numeru, gałąź wersji na scalenie. Gdy któraś
    z nich ruszyła w trakcie biegu, push nie zmienia żadnej.

Wyniki idą do pliku ze zmiennej GITHUB_OUTPUT (wersja, zamknieta, develop, scalenie), a zdania
o tym, co się stało, do podsumowania joba (GITHUB_STEP_SUMMARY). Błąd kończy skrypt kodem 1
z przyczyną w logu (::error::) i w podsumowaniu, zanim cokolwiek trafi do origin. Test na
lokalnych repozytoriach git: tests/test_zamkniecie_wersji.py.
"""

import argparse
import os
import re
import subprocess
import sys

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
SHA_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
BRANCH_PREFIX = "release/"
UNRELEASED = "## [Unreleased]"
# definicja odnośnika z dołu pliku, np. „[3.2.0]: https://…”, to nie treść sekcji
LINK_DEFINITION_RE = re.compile(r"^\[[^\]]+\]:\s*\S")
RULES = "CONTRIBUTING.md, zasada 3"
REOPEN = "Zamknij i otwórz ponownie PR do main: bieg zamknięcia ruszy od nowa."
AFTER_FIX = "Potem zamknij i otwórz ponownie PR do main: bieg zamknięcia ruszy od nowa."


class Stop(Exception):
    """Przyczyna, dla której zamknięcie się zatrzymuje; trafia do logu i do podsumowania joba."""


def git(*args, check=True):
    """Polecenie git w bieżącym katalogu; wynik z wyjściem w bajtach (pliki czyta się bez zmian końców linii)."""
    result = subprocess.run(["git", *args], capture_output=True)
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise Stop(f"git {' '.join(args)} kończy się kodem {result.returncode}: {detail}")
    return result


def git_text(*args, check=True):
    return git(*args, check=check).stdout.decode("utf-8", "replace").strip()


def append(variable, text):
    path = os.environ.get(variable)
    if path:
        with open(path, "a", encoding="utf-8", newline="\n") as file:
            file.write(text)


def set_output(**values):
    for name, value in values.items():
        print(f"{name}={value}")
        append("GITHUB_OUTPUT", f"{name}={value}\n")


def note(text):
    print(text)
    append("GITHUB_STEP_SUMMARY", text + "\n\n")


def report(error):
    """Przyczyna błędu jako polecenie ::error:: (w jednej linii: %, CR i LF zakodowane) i zdanie w podsumowaniu."""
    message = str(error)
    print("::error::" + message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A"))
    append("GITHUB_STEP_SUMMARY", f"**Zamknięcie wersji zatrzymane, nic nie trafiło do origin.** {message}\n\n")


def read(path):
    with open(path, encoding="utf-8", newline="") as file:
        return file.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as file:
        file.write(text)


def version_key(version):
    return tuple(int(part) for part in version.split("."))


def version_from_branch(branch):
    version = branch[len(BRANCH_PREFIX):] if branch.startswith(BRANCH_PREFIX) else ""
    if not VERSION_RE.match(version):
        raise Stop(f"Gałąź {branch} nie ma postaci release/X.Y.Z, np. release/3.3.0 ({RULES}).")
    return version


def parse_version(text, where):
    version = text.strip()
    if not VERSION_RE.match(version):
        raise Stop(f"VERSION {where} nie ma numeru w postaci X.Y.Z (jest „{version}”).")
    return version


def headings(lines, matches):
    return [i for i, line in enumerate(lines) if matches(line.rstrip("\r\n"))]


def version_heading(version):
    """Nagłówek sekcji wersji po jego początku, jak w release.yml i post-bmc.ps1: pasuje też z datą."""
    prefix = f"## [{version}]"
    return lambda line: line.startswith(prefix)


def section_body(lines, start):
    """Linie sekcji spod nagłówka start do następnego nagłówka drugiego stopnia."""
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return lines[start + 1:end]


def has_content(body):
    """Czy sekcja coś wydaje: same puste linie, nagłówki (### Added bez wpisów) i odnośniki to pusta sekcja."""
    for line in body:
        text = line.strip()
        if text and not text.startswith("#") and not LINK_DEFINITION_RE.match(text):
            return True
    return False


def close_changelog(text, version):
    """CHANGELOG.md z develop z nagłówkiem „## [Unreleased]” zmienionym na „## [X.Y.Z]”, bez daty."""
    lines = text.splitlines(keepends=True)
    if headings(lines, version_heading(version)):
        raise Stop(f"CHANGELOG.md na develop ma już sekcję ## [{version}], choć VERSION ma inny numer. "
                   "Popraw to zwykłym PR-em do develop. " + AFTER_FIX)
    unreleased = headings(lines, lambda line: line.rstrip() == UNRELEASED)
    if not unreleased:
        raise Stop(f"CHANGELOG.md na develop nie ma sekcji {UNRELEASED}, więc nie ma czego wydać. Wpisy wersji "
                   f"idą pod {UNRELEASED} zwykłym PR-em do develop. " + AFTER_FIX)
    if len(unreleased) > 1:
        raise Stop(f"CHANGELOG.md na develop ma {len(unreleased)} nagłówki {UNRELEASED}; zostaw jeden, "
                   "zwykłym PR-em do develop. " + AFTER_FIX)
    at = unreleased[0]
    if not has_content(section_body(lines, at)):
        raise Stop(f"Sekcja {UNRELEASED} w CHANGELOG.md na develop jest pusta, więc nie ma czego wydać. Wpisy "
                   "wersji idą do niej zwykłym PR-em do develop. " + AFTER_FIX)
    line = lines[at]
    lines[at] = f"## [{version}]" + line[len(line.rstrip("\r\n")):]
    return "".join(lines)


def number_commit(develop, version, previous):
    """Commit numeru na wierzchu develop: VERSION i nagłówek sekcji w CHANGELOG.md, nic więcej."""
    # Sprawdzenia changelogu przed checkoutem: ich błąd zostawia katalog roboczy bez zmian
    changelog = close_changelog(git("show", f"{develop}:CHANGELOG.md").stdout.decode("utf-8"), version)
    git("checkout", "--quiet", "--detach", develop)
    old = read("VERSION")
    # koniec linii jak w katalogu roboczym (CRLF na Windows z core.autocrlf), git i tak zapisze LF
    write("VERSION", version + (old[len(old.rstrip("\r\n")):] or "\n"))
    write("CHANGELOG.md", changelog)
    git("add", "VERSION", "CHANGELOG.md")
    git("commit", "--quiet", "-m", f"chore(release): wersja {version}", "-m",
        f"VERSION {version} (było {previous}) i sekcja [{version}] w CHANGELOG.md zamiast [Unreleased], "
        f"bez daty: dzień wydania dopisuje się po wydaniu. Zamknięcie wersji przy otwarciu PR-a "
        f"z release/{version} do main.")
    return git_text("rev-parse", "HEAD")


def prepare(branch):
    version = version_from_branch(branch)
    set_output(wersja=version)
    if git_text("status", "--porcelain"):
        raise Stop("Katalog roboczy nie jest czysty, a zamknięcie zaczyna od świeżego checkoutu gałęzi wersji.")
    if parse_version(git_text("show", "HEAD:VERSION"), f"na {branch}") == version:
        set_output(zamknieta="tak")
        note(f"VERSION na {branch} ma już numer {version} (poprawka produkcji albo drugi PR po nieudanym "
             "wydaniu), więc gałąź zostaje bez zmian, a workflow robi tylko wpis „Post BMC” w Notion, jeśli "
             "go jeszcze nie ma.")
        return

    start = git_text("rev-parse", "HEAD")
    git("fetch", "--quiet", "--no-tags", "origin", "+refs/heads/develop:refs/remotes/origin/develop")
    develop = git_text("rev-parse", "refs/remotes/origin/develop")
    on_develop = parse_version(git_text("show", f"{develop}:VERSION"), "na develop")
    if on_develop == version:
        commit = develop
        note(f"develop ma już numer {version}, więc commitu numeru nie ma: do {branch} idzie develop, jaki jest.")
    elif version_key(on_develop) > version_key(version):
        raise Stop(f"develop ma numer {on_develop}, wyższy niż {version} z nazwy {branch}. Numer nowej wersji "
                   f"musi być wyższy niż na develop i niż każdej czekającej wersji ({RULES}).")
    else:
        commit = number_commit(develop, version, on_develop)
        git("checkout", "--quiet", "--detach", start)

    merge = git("merge", "--no-ff", "--no-edit", "-m", f"Merge branch 'develop' into {branch}", commit,
                check=False)
    if merge.returncode != 0:
        conflicts = git_text("diff", "--name-only", "--diff-filter=U", check=False).split()
        git("merge", "--abort", check=False)
        if conflicts:
            raise Stop(f"Scalenie develop do {branch} daje konflikty ({', '.join(conflicts)}): gałąź wersji ma "
                       "zmiany, których develop nie ma, czyli brakuje scalenia w przód z zasady 9 albo 10. Dokończ "
                       "je PR-em do develop. " + AFTER_FIX)
        detail = (merge.stderr or merge.stdout).decode("utf-8", "replace").strip()
        raise Stop(f"Scalenie develop do {branch} się nie udało: {detail}")
    result = git_text("rev-parse", "HEAD")
    set_output(zamknieta="nie", develop=commit, scalenie=result)
    note(f"Commit numeru {version} dla develop: {commit}. Scalenie develop do {branch}: {result}. Testy biegną "
         "na tym scaleniu, a develop i gałąź wersji idą do origin dopiero po nich, jednym pushem.")


def push(branch, develop, merge):
    version_from_branch(branch)
    for name, sha in (("develop", develop), ("scalenie", merge)):
        if not SHA_RE.match(sha):
            raise Stop(f"„{sha}” to nie skrót commitu ({name}).")
    result = git("push", "--atomic", "--porcelain", "origin", f"{develop}:refs/heads/develop",
                 f"{merge}:refs/heads/{branch}", check=False)
    text = (result.stdout + result.stderr).decode("utf-8", "replace")
    print(text.strip())
    if result.returncode != 0:
        if "workflows" in text and "permission" in text:
            raise Stop(f"GitHub odrzucił push: wersja zmienia pliki w .github/workflows, a token GITHUB_TOKEN nie "
                       f"ma uprawnienia workflows, więc develop i {branch} zostały bez zmian. Zamknij tę wersję "
                       f"ręcznie ({RULES}, „By hand”).")
        if re.search(r"non-fast-forward|fetch first|stale info", text):
            raise Stop(f"Push odrzucony: develop albo {branch} ruszyły w trakcie biegu, a git push --atomic nie "
                       "zmienił żadnej z nich (zasada 4: w trakcie zamknięcia nie scalaj do develop pracy "
                       "następnej wersji). " + REOPEN)
        raise Stop(f"Push odrzucony (szczegóły w logu wyżej): git push --atomic nie zmienił ani develop, ani "
                   f"{branch}. " + REOPEN)
    note(f"Wypchnięte jednym pushem: develop na {develop}, {branch} na {merge}.")


def main(argv=None):
    # polskie znaki w logu i podsumowaniu także tam, gdzie konsola ma inne kodowanie (Windows)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Zamknięcie wersji przy otwarciu PR-a z release/X.Y.Z do main.")
    steps = parser.add_subparsers(dest="step", required=True)
    step = steps.add_parser("przygotuj", help="commit numeru na develop i scalenie do gałęzi wersji, bez pushu")
    step.add_argument("galaz", help="gałąź wersji release/X.Y.Z, na której stoi katalog roboczy")
    step = steps.add_parser("wypchnij", help="develop i gałąź wersji jednym git push --atomic")
    step.add_argument("galaz", help="gałąź wersji release/X.Y.Z")
    step.add_argument("develop", help="commit, na który idzie develop")
    step.add_argument("scalenie", help="commit, na który idzie gałąź wersji")
    args = parser.parse_args(argv)
    try:
        os.chdir(git_text("rev-parse", "--show-toplevel"))
        if args.step == "przygotuj":
            prepare(args.galaz)
        else:
            push(args.galaz, args.develop, args.scalenie)
    except Stop as error:
        report(error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
