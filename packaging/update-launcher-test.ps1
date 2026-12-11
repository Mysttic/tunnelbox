<#
.SYNOPSIS
    Test helpera aktualizacji update-launcher.ps1 bez GitHuba: atrapa API wydań na localhost.

.DESCRIPTION
    Uruchamia update-launcher.ps1 w osobnym procesie tego samego PowerShella (w CI Windows PowerShell 5.1, jak
    u użytkowników) z adresem atrapy w -ReleasesApi i z LOCALAPPDATA w katalogu tymczasowym, więc nie dotyka
    zainstalowanego Tunnelboxa. Sprawdza, że helper kończy się kodem 1, pokazuje właściwy komunikat i adres
    strony do ręcznego pobrania, czeka na Enter i niczego nie instaluje, gdy: numer wersji jest zły, na stronie
    wydań nie ma wydania (albo jest tylko szkic i wydanie wstępne), wydanie nie ma paczki, adres paczki nie
    prowadzi do github.com/Mysttic/tunnelbox/releases/download/ albo pobrany plik ma inny rozmiar niż w API.
    Przypadek kontrolny: paczka o dobrym rozmiarze, z adresem w innej wielkości liter, przechodzi do
    rozpakowania i zatrzymuje się dopiero na braku start.ps1, więc nic nie uruchamia. Na początek wywołanie
    jak z protokołu tunnelbox-update:// (sam adres, bez -ReleasesApi) w trybie diagnostycznym.

    Pobranie i czekanie na Enter zastępują funkcje Invoke-WebRequest i Read-Host w skrypcie, który uruchamia
    helper: zapisują wywołanie, a pobranie kopiuje przygotowany plik. Funkcja ma pierwszeństwo przed poleceniem
    o tej samej nazwie, więc żaden przypadek nie sięga do prawdziwego GitHuba. Kończy się kodem 1, gdy któreś
    sprawdzenie nie przejdzie (Mysttic/tunnelbox#21).

.EXAMPLE
    powershell -File packaging\update-launcher-test.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-StrictMode -Version Latest

$launcher = Join-Path $PSScriptRoot 'update-launcher.ps1'
$shell = (Get-Process -Id $PID).Path
$work = Join-Path ([System.IO.Path]::GetTempPath()) "update-launcher-test-$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory -Path $work | Out-Null

$version = '3.4.5'
$tag = "v$version"
$assetName = "tunnelbox-$version.zip"
$downloadUrl = "https://github.com/Mysttic/tunnelbox/releases/download/$tag/$assetName"
$pageUrl = 'https://programistticsolutions.com/tunnelbox/'
$failures = New-Object System.Collections.Generic.List[string]
$savedEnvironment = @{}
foreach ($name in 'LOCALAPPDATA', 'TUNNELBOX_UPDATE_TEST') {
    $savedEnvironment[$name] = [Environment]::GetEnvironmentVariable($name)
}
$env:TUNNELBOX_UPDATE_TEST = $null

# Pliki, które „pobiera” zastępcze Invoke-WebRequest: krótki (1000 bajtów) i paczka zip z katalogiem wersji,
# ale bez start.ps1
$shortFile = Join-Path $work 'krotki.bin'
[System.IO.File]::WriteAllBytes($shortFile, (New-Object byte[] 1000))
$packageDir = Join-Path (Join-Path $work 'pakiet') "tunnelbox-$version"
New-Item -ItemType Directory -Path $packageDir | Out-Null
[System.IO.File]::WriteAllText((Join-Path $packageDir 'README.txt'), 'atrapa paczki')
$packageZip = Join-Path $work $assetName
Compress-Archive -Path $packageDir -DestinationPath $packageZip
$packageSize = (Get-Item -LiteralPath $packageZip).Length

# Skrypt uruchamiający helper tak, jak robi to Windows (adres jako pierwszy argument), z atrapą API
$runnerTemplate = @'
param([string]$Url, [string]$Api)
function Invoke-WebRequest {
    param([string]$Uri, [string]$OutFile, [int]$TimeoutSec, [switch]$UseBasicParsing)
    Add-Content -LiteralPath '__LOG__' -Value "download $Uri"
    Copy-Item -LiteralPath '__PAYLOAD__' -Destination $OutFile
}
function Read-Host {
    param([Parameter(Position = 0)][string]$Prompt)
    Add-Content -LiteralPath '__LOG__' -Value "enter $Prompt"
}
& '__LAUNCHER__' $Url -ReleasesApi $Api
exit $LASTEXITCODE
'@

$state = [hashtable]::Synchronized(@{
        Releases = '[]'
        Requests = [System.Collections.ArrayList]::Synchronized((New-Object System.Collections.ArrayList))
    })

# Atrapa API wydań GitHuba: lista wydań pod /repos/Mysttic/tunnelbox/releases, na resztę 404; każde zapytanie
# trafia do $State.Requests
$serve = {
    param($Listener, $State)
    while ($Listener.IsListening) {
        try { $context = $Listener.GetContext() } catch { break }
        try {
            $request = $context.Request
            [void]$State.Requests.Add([pscustomobject]@{
                    Method = $request.HttpMethod
                    Path = $request.Url.PathAndQuery
                    Accept = $request.Headers['Accept']
                    UserAgent = $request.UserAgent
                })
            $status = 200
            $json = $State.Releases
            if ($request.Url.AbsolutePath -ne '/repos/Mysttic/tunnelbox/releases') {
                $status = 404
                $json = '{"message":"Not Found"}'
            }
            $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
            $context.Response.StatusCode = $status
            $context.Response.ContentType = 'application/json; charset=utf-8'
            $context.Response.OutputStream.Write($bytes, 0, $bytes.Length)
        }
        finally { $context.Response.Close() }
    }
}

function New-Asset([string]$Name, [string]$Url, [long]$Size) {
    [ordered]@{ name = $Name; browser_download_url = $Url; size = $Size }
}

function New-Release([string]$Tag, [object[]]$Assets, [bool]$Draft = $false, [bool]$Prerelease = $false) {
    [ordered]@{ tag_name = $Tag; draft = $Draft; prerelease = $Prerelease; assets = @($Assets) }
}

function ConvertTo-ReleaseList([object[]]$Releases) {
    ConvertTo-Json -InputObject @($Releases) -Depth 5 -Compress
}

# Helper w osobnym procesie, z LOCALAPPDATA w nowym katalogu tymczasowym. Wynik: wyjście, kod wyjścia, zapytania
# do atrapy, adresy „pobranych” plików, liczba czekań na Enter i katalog %LOCALAPPDATA%\Tunnelbox
function Invoke-Launcher([string]$Name, [string]$Url, [string]$Releases = '[]', [string]$Payload = $shortFile) {
    Write-Host "Przypadek: $Name"
    $state.Releases = $Releases
    $state.Requests.Clear()
    $id = [guid]::NewGuid().ToString('N')
    $appData = Join-Path $work "appdata-$id"
    New-Item -ItemType Directory -Path $appData | Out-Null
    $log = Join-Path $work "wywolania-$id.log"
    $runner = Join-Path $work "uruchom-$id.ps1"
    $text = $runnerTemplate.Replace('__LOG__', $log.Replace("'", "''")).Replace('__PAYLOAD__', $Payload.Replace("'", "''")).Replace('__LAUNCHER__', $launcher.Replace("'", "''"))
    # BOM: Windows PowerShell 5.1 czyta plik bez niego w stronie kodowej ANSI, a ścieżka może mieć polskie litery
    [System.IO.File]::WriteAllText($runner, $text, (New-Object System.Text.UTF8Encoding $true))
    $env:LOCALAPPDATA = $appData
    $ErrorActionPreference = 'Continue'
    $output = & $shell -NoProfile -ExecutionPolicy Bypass -File $runner -Url $Url -Api $api 2>&1 | Out-String
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    $env:LOCALAPPDATA = $savedEnvironment['LOCALAPPDATA']
    $calls = @(if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log })
    [pscustomobject]@{
        Output = $output
        Code = $code
        Requests = @($state.Requests.ToArray())
        Downloads = @($calls | Where-Object { $_ -like 'download *' } | ForEach-Object { $_.Substring(9) })
        Enter = @($calls | Where-Object { $_ -like 'enter *' }).Count
        AppHome = Join-Path $appData 'Tunnelbox'
    }
}

function Test-That([string]$Name, [bool]$Condition) {
    if ($Condition) { Write-Host "  OK    $Name" }
    else {
        Write-Host "  BŁĄD  $Name"
        $failures.Add($Name)
    }
}

# Helper zatrzymany z komunikatem: kod 1, komunikat, adres strony do ręcznego pobrania i okno otwarte do Enter
function Test-Stopped($Run, [string]$Message) {
    Test-That 'kod wyjścia 1' ($Run.Code -eq 1)
    Test-That "komunikat: $Message" ($Run.Output.Contains($Message))
    Test-That 'adres strony do ręcznego pobrania' ($Run.Output.Contains($pageUrl))
    Test-That 'czeka na Enter przed zamknięciem okna' ($Run.Enter -eq 1)
}

# Jedno zapytanie do API wydań, takie jak do GitHuba: GET z per_page=100, nagłówkami Accept i User-Agent
function Test-ApiRequest($Run) {
    Test-That 'jedno zapytanie do atrapy' ($Run.Requests.Count -eq 1)
    if ($Run.Requests.Count -ne 1) { return }
    $request = $Run.Requests[0]
    Test-That 'GET listy wydań z per_page=100' ($request.Method -eq 'GET' -and $request.Path -eq '/repos/Mysttic/tunnelbox/releases?per_page=100')
    Test-That 'nagłówki Accept i User-Agent' ($request.Accept -eq 'application/vnd.github+json' -and $request.UserAgent -eq 'Tunnelbox-Panel')
}

# Helper zatrzymany przed pobraniem: nic nie pobrał i nie założył katalogu Tunnelbox w LOCALAPPDATA
function Test-NothingDownloaded($Run) {
    Test-That 'bez pobierania' ($Run.Downloads.Count -eq 0)
    Test-That 'bez katalogu Tunnelbox w LOCALAPPDATA' (-not (Test-Path -LiteralPath $Run.AppHome))
}

$probe = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, 0)
$probe.Start()
$port = $probe.LocalEndpoint.Port
$probe.Stop()
$listener = New-Object System.Net.HttpListener
$listener.Prefixes.Add("http://localhost:$port/")
$listener.Start()
$server = [powershell]::Create()
[void]$server.AddScript($serve).AddArgument($listener).AddArgument($state)
$handle = $server.BeginInvoke()
$api = "http://localhost:$port/repos/Mysttic/tunnelbox/releases?per_page=100"

try {
    $goodAsset = New-Asset $assetName $downloadUrl $packageSize

    # Tak helper uruchamia Windows: sam adres jako pierwszy argument, API domyślne. Tryb diagnostyczny kończy
    # się po rozbiorze adresu, przed siecią
    $before = $failures.Count
    Write-Host 'Przypadek: wywołanie jak z protokołu, tryb diagnostyczny'
    $env:TUNNELBOX_UPDATE_TEST = '1'
    $ErrorActionPreference = 'Continue'
    $output = & $shell -NoProfile -ExecutionPolicy Bypass -File $launcher "tunnelbox-update://install?version=$version" 2>&1 | Out-String
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    $env:TUNNELBOX_UPDATE_TEST = $null
    Test-That 'kod wyjścia 0' ($code -eq 0)
    Test-That "numer wersji z adresu: OK: $version" ($output.Contains("OK: $version"))
    if ($failures.Count -gt $before) { Write-Host $output }

    foreach ($url in @(
            'tunnelbox-update://install',
            'tunnelbox-update://install?version=3.4',
            'tunnelbox-update://install?version=3.4.5-rc1',
            'tunnelbox-update://install?version=..%2F3.4.5',
            'tunnelbox-update://install?version=3.4.5%26calc'
        )) {
        $before = $failures.Count
        $run = Invoke-Launcher "zły numer wersji: $url" $url (ConvertTo-ReleaseList @(New-Release $tag @($goodAsset)))
        Test-Stopped $run 'Invalid version number'
        Test-That 'bez zapytań do atrapy' ($run.Requests.Count -eq 0)
        Test-NothingDownloaded $run
        if ($failures.Count -gt $before) { Write-Host $run.Output }
    }

    $before = $failures.Count
    $run = Invoke-Launcher 'brak wydania' "tunnelbox-update://install?version=$version" (ConvertTo-ReleaseList @(
            New-Release 'v3.4.4' @(New-Asset 'tunnelbox-3.4.4.zip' 'https://github.com/Mysttic/tunnelbox/releases/download/v3.4.4/tunnelbox-3.4.4.zip' 1000)
        ))
    Test-Stopped $run "Release $tag was not found on the releases page."
    Test-ApiRequest $run
    Test-NothingDownloaded $run
    if ($failures.Count -gt $before) { Write-Host $run.Output }

    $before = $failures.Count
    $run = Invoke-Launcher 'tylko szkic i wydanie wstępne' "tunnelbox-update://install?version=$version" (ConvertTo-ReleaseList @(
            (New-Release $tag @($goodAsset) -Draft $true),
            (New-Release $tag @($goodAsset) -Prerelease $true)
        ))
    Test-Stopped $run "Release $tag was not found on the releases page."
    Test-ApiRequest $run
    Test-NothingDownloaded $run
    if ($failures.Count -gt $before) { Write-Host $run.Output }

    $before = $failures.Count
    $run = Invoke-Launcher 'brak paczki' "tunnelbox-update://install?version=$version" (ConvertTo-ReleaseList @(
            New-Release $tag @(
                (New-Asset "tunnelbox-$version.tar.gz" "https://github.com/Mysttic/tunnelbox/releases/download/$tag/tunnelbox-$version.tar.gz" 1000),
                (New-Asset 'tunnelbox-3.4.4.zip' "https://github.com/Mysttic/tunnelbox/releases/download/$tag/tunnelbox-3.4.4.zip" 1000)
            )
        ))
    Test-Stopped $run "Release $tag does not contain the file $assetName."
    Test-ApiRequest $run
    Test-NothingDownloaded $run
    if ($failures.Count -gt $before) { Write-Host $run.Output }

    foreach ($url in @(
            "http://localhost:$port/Mysttic/tunnelbox/releases/download/$tag/$assetName",
            "http://github.com/Mysttic/tunnelbox/releases/download/$tag/$assetName",
            "https://github.com/Mysttic/tunnelbox-fork/releases/download/$tag/$assetName",
            "https://github.com/Inny/tunnelbox/releases/download/$tag/$assetName",
            "https://github.com.example.com/Mysttic/tunnelbox/releases/download/$tag/$assetName",
            "https://objects.githubusercontent.com/github-production-release-asset/$assetName"
        )) {
        $before = $failures.Count
        $run = Invoke-Launcher "plik spoza strony wydań: $url" "tunnelbox-update://install?version=$version" (ConvertTo-ReleaseList @(
                New-Release $tag @(New-Asset $assetName $url $packageSize)
            ))
        Test-Stopped $run 'The file address does not come from the releases page'
        # zapytanie o plik z atrapy (pierwszy adres) też by tu trafiło
        Test-ApiRequest $run
        Test-NothingDownloaded $run
        if ($failures.Count -gt $before) { Write-Host $run.Output }
    }

    $before = $failures.Count
    $run = Invoke-Launcher 'zły rozmiar' "tunnelbox-update://install?version=$version" (ConvertTo-ReleaseList @(
            New-Release $tag @(New-Asset $assetName $downloadUrl 2048)
        ))
    Test-Stopped $run 'The downloaded file is incomplete'
    Test-ApiRequest $run
    Test-That 'jedno pobranie, ze strony wydań' ($run.Downloads.Count -eq 1 -and $run.Downloads[0] -eq $downloadUrl)
    Test-That 'niepełny plik usunięty' (-not (Test-Path -LiteralPath (Join-Path $run.AppHome $assetName)))
    Test-That 'bez rozpakowania' (-not (Test-Path -LiteralPath (Join-Path $run.AppHome "versions\tunnelbox-$version")))
    if ($failures.Count -gt $before) { Write-Host $run.Output }

    # Kontrola: rozmiar zgodny, adres w innej wielkości liter (GitHub jej nie rozróżnia), więc helper pobiera
    # i rozpakowuje, a zatrzymuje się na braku start.ps1, zanim cokolwiek uruchomi
    $before = $failures.Count
    $mixedCaseUrl = "https://github.com/mysttic/TUNNELBOX/releases/download/$tag/$assetName"
    $run = Invoke-Launcher 'kontrola: dobry rozmiar, paczka bez start.ps1' "tunnelbox-update://install?version=$version" (ConvertTo-ReleaseList @(
            New-Release $tag @(New-Asset $assetName $mixedCaseUrl $packageSize)
        )) $packageZip
    Test-Stopped $run 'The package does not contain start.ps1'
    Test-ApiRequest $run
    Test-That 'jedno pobranie, adres w innej wielkości liter' ($run.Downloads.Count -eq 1 -and $run.Downloads[0] -eq $mixedCaseUrl)
    Test-That 'paczka rozpakowana do versions' (Test-Path -LiteralPath (Join-Path $run.AppHome "versions\tunnelbox-$version\README.txt"))
    Test-That 'plik zip usunięty po rozpakowaniu' (-not (Test-Path -LiteralPath (Join-Path $run.AppHome $assetName)))
    if ($failures.Count -gt $before) { Write-Host $run.Output }
}
finally {
    $listener.Stop()
    $listener.Close()
    try { [void]$server.EndInvoke($handle) } catch { }
    $server.Dispose()
    foreach ($name in $savedEnvironment.Keys) { [Environment]::SetEnvironmentVariable($name, $savedEnvironment[$name]) }
    Remove-Item -LiteralPath $work -Recurse -Force
}

if ($failures.Count) {
    Write-Host "Nie przeszło: $($failures.Count) ($($failures -join '; '))."
    exit 1
}
Write-Host 'Wszystkie sprawdzenia przeszły.'
exit 0
