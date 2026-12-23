<#
.SYNOPSIS
    Analiza statyczna każdego skryptu .ps1 z repozytorium: parser PowerShella i PSScriptAnalyzer.

.DESCRIPTION
    Bierze pliki .ps1 śledzone przez git i każdy z nich:
    - parsuje parserem PowerShella, w którym sam biegnie. W CI to Windows PowerShell 5.1, ten sam co
      u użytkowników, więc składnia dostępna dopiero w pwsh 7 (np. &&, ?? albo operator
      trójargumentowy) pada tu, a nie przy pierwszym uruchomieniu u kogoś na Windows;
    - sprawdza PSScriptAnalyzer ze stałym zestawem reguł z PSScriptAnalyzerSettings.psd1.
    Każdy błąd wypisuje jako adnotację GitHub Actions (::error file=...,line=...,col=...::), więc
    w PR-ze stoi przy swojej linii, a lokalnie i tak widać plik i miejsce. Kończy się kodem 1, gdy
    któryś plik ma błąd albo gdy brakuje modułu PSScriptAnalyzer (Mysttic/tunnelbox#21).

.EXAMPLE
    powershell -File .github\scripts\analiza-ps1.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Write-Finding([string]$File, [int]$Line, [int]$Column, [string]$Message) {
    # Znaki nowej linii i % kodowane tak, jak wymaga składnia poleceń workflow
    $text = $Message.Replace('%', '%25').Replace("`r", '%0D').Replace("`n", '%0A')
    Write-Host "::error file=$File,line=$Line,col=$Column::$text"
}

$root = git -C $PSScriptRoot rev-parse --show-toplevel
if ($LASTEXITCODE) { throw "Skrypt nie leży w repozytorium git: $PSScriptRoot" }
$files = @(git -C $root ls-files '*.ps1')
if (-not $files) { throw 'git ls-files nie zwrócił żadnego pliku .ps1.' }

$analyzer = Get-Module -ListAvailable -Name PSScriptAnalyzer | Sort-Object Version -Descending | Select-Object -First 1
if (-not $analyzer) {
    Write-Host '::error::Brak modułu PSScriptAnalyzer. Instalacja: Install-Module PSScriptAnalyzer -Scope CurrentUser'
    exit 1
}
Import-Module -Name $analyzer.Path
$settings = Join-Path $root 'PSScriptAnalyzerSettings.psd1'
Write-Host "PowerShell $($PSVersionTable.PSVersion) ($($PSVersionTable.PSEdition)), PSScriptAnalyzer $($analyzer.Version), plików: $($files.Count)"

$count = 0
foreach ($file in $files) {
    $path = Join-Path $root $file
    $parseErrors = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$null, [ref]$parseErrors)
    foreach ($parseError in $parseErrors) {
        $extent = $parseError.Extent
        Write-Finding $file $extent.StartLineNumber $extent.StartColumnNumber "Parser PowerShell $($PSVersionTable.PSVersion): $($parseError.Message)"
        $count++
    }
    # Analizator na pliku, który się nie parsuje, powtórzyłby tylko te same błędy
    if ($parseErrors.Count) { continue }
    foreach ($record in @(Invoke-ScriptAnalyzer -Path $path -Settings $settings)) {
        Write-Finding $file $record.Line $record.Column "$($record.RuleName): $($record.Message)"
        $count++
    }
}

if ($count) {
    Write-Host "Błędów: $count."
    exit 1
}
Write-Host "Bez błędów: $($files.Count) plików .ps1."
exit 0
