// Reguły commitlint: job „Konwencja commitów (commitlint)” w .github/workflows/ci.yml
// i sprawdzenie lokalne z CONTRIBUTING.md („Commit messages”).
//
// Plik JS, a nie JSON, bo pomijane wiadomości (ignores) podaje się jako funkcje. Pomijamy
// tylko pusty commit otwierający gałąź wersji, „Release X.Y.Z” (CONTRIBUTING.md,
// „Release rules”, zasada 3, krok 4). Nie jest w Conventional Commits, a PR-y scalające
// w przód (zasady 9 i 10) wnoszą go do zakresu, który commitlint sprawdza. Każda inna
// wiadomość przechodzi pełne reguły; domyślne pomijanie (scalenia „Merge …”, „Revert …”)
// zostaje włączone.
module.exports = {
  extends: ["@commitlint/config-conventional"],
  rules: {
    "body-max-line-length": [0, "always", 100],
    "footer-max-line-length": [0, "always", 100],
    "subject-case": [0],
  },
  ignores: [(message) => /^Release \d+\.\d+\.\d+\s*$/.test(message)],
};
