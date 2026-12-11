<#
.SYNOPSIS
    Test skryptu post-bmc.ps1 bez Notion i bez GitHuba: atrapa API Notion na localhost i dane wydań z plików.

.DESCRIPTION
    Uruchamia post-bmc.ps1 w osobnym procesie tego samego PowerShella (Windows PowerShell 5.1 albo pwsh) na części
    3.0.0 z CHANGELOG.md i na próbnych częściach 3.1.0 i 3.0.1. Atrapa odpowiada jak API Notion: Terminy wpisów
    „Post BMC” jak w kalendarzu 26.11.2026 (najpóźniejszy 2026-12-06), wpis już istniejący, błąd serwera
    z identyfikatorem bazy i limit zapytań. Test sprawdza właściwości i treść wpisu, Termin, pominięcie wydania
    wstępnego i szkicu, duplikat, ostrzeżenie z kodem wyjścia 0 przy błędzie, tekst posta bez kodu, nazw plików
    i numerów issues, skąd pobrać (Docker Hub i strona projektu), zdanie o Fortinecie raz, przed podziękowaniem,
    oraz to, że sekrety nie trafiają do logu. Nazwa wpisu to tytuł posta, a wszystko, co skrypt pisze we wpisie, jest
    po angielsku; wersja poprawkowa ma Typ „Post BMC - Patch” (jak w Chatt, Mysttic/Chatt#162). Kończy się kodem 1,
    gdy któreś sprawdzenie nie przejdzie. Wzór: post-bmc-test.ps1 z Chatt (a ten z MystticRock).

    Wpis z zamknięcia wersji (-PullRequestUrl, issue #40): atrapa pamięta wtedy zapisane wpisy i szuka w nich
    duplikatu po filtrze zapytania, więc test przechodzi drogę wersji: podgląd i wpis przy otwarciu PR-a wydania,
    ponowne otwarcie PR-a i bieg z wydania, oba bez drugiego wpisu, także po przeredagowaniu tytułu i przy dawnej
    nazwie wpisu. Zamiast gh stoi atrapa, która zapisuje każde wywołanie: wpis przed wydaniem nie pyta GitHuba
    o wydanie, a żaden przypadek nie sięga do prawdziwego GitHuba.

.EXAMPLE
    powershell -File .github\scripts\post-bmc-test.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$script = Join-Path $PSScriptRoot 'post-bmc.ps1'
$shell = (Get-Process -Id $PID).Path
$work = Join-Path ([System.IO.Path]::GetTempPath()) "post-bmc-test-$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory -Path $work | Out-Null

$token = 'atrapa-tokenu-notion'
$dataSource = '0123456789abcdef0123456789abcdef'
$dataSourceDashed = '01234567-89ab-cdef-0123-456789abcdef'
$dockerHubUrl = 'https://hub.docker.com/r/programistticsolutions/tunnelbox'
$pageUrl = 'https://programistticsolutions.com/tunnelbox/'
$disclaimer = 'Tunnelbox is an independent project, not affiliated with or endorsed by Fortinet.'
$pullRequest = 'https://github.com/Mysttic/tunnelbox/pull/50'
$failures = New-Object System.Collections.Generic.List[string]
$savedEnvironment = @{}
foreach ($name in 'GITHUB_STEP_SUMMARY', 'GITHUB_ACTIONS', 'GITHUB_REPOSITORY', 'GITHUB_SERVER_URL', 'NOTION_TOKEN', 'NOTION_CALENDAR_DATA_SOURCE_ID', 'PATH') {
    $savedEnvironment[$name] = [Environment]::GetEnvironmentVariable($name)
}
# Bez maskowania Actions: skrypt wypisałby wtedy formy identyfikatora bazy w poleceniach ::add-mask::. Adres wydania
# z numeru składa się z domyślnego repozytorium Mysttic/tunnelbox
$env:GITHUB_ACTIONS = $null
$env:GITHUB_REPOSITORY = $null
$env:GITHUB_SERVER_URL = $null

function Write-Utf8([string]$Path, [string]$Text) {
    [System.IO.File]::WriteAllText($Path, $Text, [System.Text.UTF8Encoding]::new($false))
}

# Atrapa gh na początku PATH: zapisuje argumenty każdego wywołania i kończy się błędem
$bin = Join-Path $work 'bin'
New-Item -ItemType Directory -Path $bin | Out-Null
$ghLog = Join-Path $work 'gh.log'
if ($env:OS -eq 'Windows_NT') {
    Write-Utf8 (Join-Path $bin 'gh.cmd') "@echo off`r`necho %*>>`"$ghLog`"`r`nexit /b 1`r`n"
}
else {
    $gh = Join-Path $bin 'gh'
    Write-Utf8 $gh "#!/bin/sh`necho `"`$*`" >> '$ghLog'`nexit 1`n"
    chmod +x $gh
}
$env:PATH = $bin + [System.IO.Path]::PathSeparator + $env:PATH

function New-Release([string]$Name, [string]$Version, [bool]$Prerelease = $false, [bool]$Draft = $false) {
    $path = Join-Path $work "$Name.json"
    $flags = $Draft.ToString().ToLowerInvariant(), $Prerelease.ToString().ToLowerInvariant()
    Write-Utf8 $path ('{{"url":"https://github.com/Mysttic/tunnelbox/releases/tag/v{0}","isDraft":{1},"isPrerelease":{2}}}' -f $Version, $flags[0], $flags[1])
    $path
}

function New-PageJson([string]$Url, [string]$Start, [string]$End) {
    $endJson = if ($End) { '"' + $End + '"' } else { 'null' }
    '{{"object":"page","url":"{0}","properties":{{"Termin":{{"id":"x","type":"date","date":{{"start":"{1}","end":{2},"time_zone":null}}}}}}}}' -f $Url, $Start, $endJson
}

$calendar = '[' + ((New-PageJson 'https://www.notion.so/mystticrock-1-0-1' '2026-12-06'), (New-PageJson 'https://www.notion.so/chatt-1-0-1' '2026-12-03'), (New-PageJson 'https://www.notion.so/mysttrainings' '2026-12-01') -join ',') + ']'
$state = [hashtable]::Synchronized(@{
        Scenario = 'ok'
        Calendar = $calendar
        Existing = '[]'
        DataSource = $dataSourceDashed
        Requests = [System.Collections.ArrayList]::Synchronized((New-Object System.Collections.ArrayList))
        Remember = $false
        Created = [System.Collections.ArrayList]::Synchronized((New-Object System.Collections.ArrayList))
    })

# Atrapa API Notion: zapytanie z „sorts” to ostatnie Terminy, inne zapytanie to szukanie duplikatu, POST /v1/pages
# zapis. Z Remember atrapa pamięta zapisane wpisy (Link i nazwę) i szukanie duplikatu sprawdza je warunkami z „or”
# (equals albo starts_with)
$serve = {
    param($Listener, $State)
    while ($Listener.IsListening) {
        try { $context = $Listener.GetContext() } catch { break }
        try {
            $request = $context.Request
            $body = (New-Object System.IO.StreamReader($request.InputStream, [System.Text.Encoding]::UTF8)).ReadToEnd()
            $path = $request.Url.AbsolutePath
            [void]$State.Requests.Add([pscustomobject]@{
                    Method = $request.HttpMethod
                    Path = $path
                    NotionVersion = $request.Headers['Notion-Version']
                    Authorization = $request.Headers['Authorization']
                    Body = $body
                })
            $status = 200
            $retryAfter = $null
            if ($State.Scenario -eq 'blad') {
                $status = 500
                $json = '{"object":"error","status":500,"code":"internal_server_error","message":"Atrapa: baza ' + $State.DataSource + ' nie odpowiada."}'
            }
            elseif ($State.Scenario -eq 'limit' -and $State.Requests.Count -eq 1) {
                $status = 429
                $retryAfter = '1'
                $json = '{"object":"error","status":429,"code":"rate_limited","message":"Atrapa: limit zapytań."}'
            }
            elseif ($path -match '^/v1/data_sources/[^/]+/query$') {
                $results = if ($body -match '"sorts"') { $State.Calendar } else { $State.Existing }
                if ($State.Remember -and $body -notmatch '"sorts"') {
                    $same = @(($body | ConvertFrom-Json).filter.and[1].or)
                    $found = @($State.Created.ToArray() | Where-Object {
                            $page = $_
                            @($same | Where-Object {
                                    ($_.property -eq 'Link' -and $_.url.equals -eq $page.Link) -or
                                    ($_.property -eq 'Zadanie' -and $_.title.PSObject.Properties['equals'] -and $_.title.equals -eq $page.Title) -or
                                    ($_.property -eq 'Zadanie' -and $_.title.PSObject.Properties['starts_with'] -and $page.Title.StartsWith($_.title.starts_with, [System.StringComparison]::Ordinal))
                                }).Count -gt 0
                        })
                    if ($found.Count) { $results = '[' + (($found | ForEach-Object { '{"object":"page","url":"' + $_.Url + '"}' }) -join ',') + ']' }
                }
                $json = '{"object":"list","results":' + $results + ',"has_more":false,"next_cursor":null}'
            }
            elseif ($path -eq '/v1/pages' -and $request.HttpMethod -eq 'POST') {
                if ($State.Remember) {
                    $page = $body | ConvertFrom-Json
                    [void]$State.Created.Add([pscustomobject]@{ Link = $page.properties.Link.url; Title = $page.properties.Zadanie.title[0].text.content; Url = 'https://www.notion.so/atrapa-wpisu' })
                }
                $json = '{"object":"page","id":"atrapa","url":"https://www.notion.so/atrapa-wpisu"}'
            }
            else {
                $status = 404
                $json = '{"object":"error","status":404,"code":"object_not_found","message":"Atrapa: nie ma ' + $path + '."}'
            }
            $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
            $context.Response.StatusCode = $status
            $context.Response.ContentType = 'application/json; charset=utf-8'
            if ($retryAfter) { $context.Response.AddHeader('Retry-After', $retryAfter) }
            $context.Response.OutputStream.Write($bytes, 0, $bytes.Length)
        }
        finally { $context.Response.Close() }
    }
}

function Invoke-PostBmc([string]$Name, [string[]]$Arguments, [string]$Scenario = 'ok', [bool]$Secrets = $true) {
    Write-Host "Przypadek: $Name"
    $state.Scenario = $Scenario
    $state.Requests.Clear()
    $summary = Join-Path $work "podsumowanie-$([guid]::NewGuid().ToString('N')).md"
    Write-Utf8 $summary ''
    $env:GITHUB_STEP_SUMMARY = $summary
    $env:NOTION_TOKEN = if ($Secrets) { $token } else { $null }
    $env:NOTION_CALENDAR_DATA_SOURCE_ID = if ($Secrets) { $dataSource } else { $null }
    $ErrorActionPreference = 'Continue'
    $output = & $shell -NoProfile -ExecutionPolicy Bypass -File $script -ApiBase $api -Today '2026-11-26' @Arguments 2>&1 | Out-String
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    $requests = @($state.Requests.ToArray())
    [pscustomobject]@{
        Output = $output
        Code = $code
        Summary = [System.IO.File]::ReadAllText($summary, [System.Text.Encoding]::UTF8)
        Requests = $requests
        Pages = @($requests | Where-Object { $_.Path -eq '/v1/pages' })
    }
}

function Test-That([string]$Name, [bool]$Condition) {
    if ($Condition) { Write-Host "  OK    $Name" }
    else {
        Write-Host "  BŁĄD  $Name"
        $failures.Add($Name)
    }
}

# Wynik przypadku: kod 0 (błąd nie oznacza wydania jako nieudanego), log bez tokenu i identyfikatora bazy; po błędzie
# sprawdzenia cały log skryptu dla diagnozy
function Test-Run($Run, [int]$FailuresBefore) {
    Test-That 'kod wyjścia 0' ($Run.Code -eq 0)
    $secretInLog = $Run.Output.Contains($token) -or $Run.Output.Contains($dataSource) -or $Run.Output.Contains($dataSourceDashed)
    $secretInSummary = $Run.Summary.Contains($token) -or $Run.Summary.Contains($dataSource) -or $Run.Summary.Contains($dataSourceDashed)
    Test-That 'sekrety poza logiem i podsumowaniem' (-not $secretInLog -and -not $secretInSummary)
    if ($failures.Count -gt $FailuresBefore) { Write-Host $Run.Output }
}

# Treść zapisanego wpisu z zapytania POST /v1/pages albo $null (i błąd sprawdzenia), gdy zapisu nie było
function Get-WrittenPage($Run) {
    Test-That 'jeden zapis wpisu' ($Run.Pages.Count -eq 1)
    if ($Run.Pages.Count -ne 1) { return $null }
    $Run.Pages[0].Body | ConvertFrom-Json
}

function Get-BlockText($Block) {
    $content = $Block.($Block.type)
    (@($content.rich_text) | ForEach-Object { $_.text.content }) -join ''
}

function Get-Children($Block) {
    $content = $Block.($Block.type)
    if ($content.PSObject.Properties['children']) { return @($content.children) }
    @()
}

function Get-PageText($Blocks) {
    @($Blocks | ForEach-Object { '{0}: {1}' -f $_.type, (Get-BlockText $_) })
}

# Adresy odnośników w tekście bloku
function Get-LinkUrl($Block) {
    $content = $Block.($Block.type)
    @(@($content.rich_text) | Where-Object { $_.text.PSObject.Properties['link'] } | ForEach-Object { $_.text.link.url })
}

# Teksty instrukcji publikacji: punkty w ramce na początku wpisu
function Get-Notes($Blocks) {
    $callout = @($Blocks)[0]
    @(Get-Children $callout | ForEach-Object { Get-BlockText $_ })
}

# Tekst posta do skopiowania: bloki od nagłówka „Text to copy” do zwiniętego changelogu, z dziećmi
function Get-PostLines($Blocks) {
    $lines = New-Object System.Collections.Generic.List[string]
    $inside = $false
    foreach ($block in @($Blocks)) {
        if ($block.type -eq 'heading_2') { $inside = $true; continue }
        if ($block.type -eq 'toggle') { break }
        if (-not $inside) { continue }
        $lines.Add((Get-BlockText $block))
        foreach ($child in @(Get-Children $block)) { $lines.Add((Get-BlockText $child)) }
    }
    $lines.ToArray()
}

# Punkty „What changed”: wszystkie punkty posta bez dwóch o tym, skąd pobrać
function Get-Changes($Text) {
    @($Text -like 'bulleted_list_item:*' | Where-Object { $_ -notmatch ': The (image on Docker Hub|package for Windows)' })
}

# Zasady treści z #16: w tekście posta nie ma kodu, nazw plików ani numerów issues
function Test-PostClean($Blocks) {
    $dirty = @(Get-PostLines $Blocks | Where-Object { $_ -match '`|#\d|\b[\w-]+\.(py|md|ya?ml|json|txt|ps1|sh|bat|zip|enc)\b' })
    Test-That 'tekst posta bez kodu, nazw plików i numerów issues' ($dirty.Count -eq 0)
    foreach ($line in $dirty) { Write-Host "        $line" }
}

# Skąd pobrać: Docker Hub (sklep Tunnelboxa) i strona projektu z paczką; na końcu zdanie o Fortinecie, raz,
# i podziękowanie
function Test-Download($Blocks) {
    $get = @($Blocks | Where-Object { (Get-BlockText $_) -eq 'Get Tunnelbox:' })
    Test-That 'Get Tunnelbox pogrubione' ($get.Count -eq 1 -and $get[0].type -eq 'paragraph' -and $get[0].paragraph.rich_text[0].annotations.bold)
    $hub = @($Blocks | Where-Object { (Get-BlockText $_) -like 'The image on Docker Hub:*' })
    Test-That 'Docker Hub: odnośnik' ($hub.Count -eq 1 -and (@(Get-LinkUrl $hub[0]) -join ' ') -eq $dockerHubUrl -and (Get-BlockText $hub[0]) -eq 'The image on Docker Hub: hub.docker.com/r/programistticsolutions/tunnelbox')
    $package = @($Blocks | Where-Object { (Get-BlockText $_) -like 'The package for Windows*' })
    Test-That 'paczka: odnośnik do strony projektu' ($package.Count -eq 1 -and (@(Get-LinkUrl $package[0]) -join ' ') -eq $pageUrl -and (Get-BlockText $package[0]) -eq 'The package for Windows, macOS and Linux, with the install steps: programistticsolutions.com/tunnelbox/')
    $lines = @(Get-PostLines $Blocks)
    $fortinet = @($lines | Where-Object { $_ -like '*not affiliated with or endorsed by Fortinet*' })
    Test-That 'zdanie o Fortinecie raz, przed podziękowaniem' ($fortinet.Count -eq 1 -and $lines.Count -ge 2 -and $lines[$lines.Count - 2] -eq $disclaimer -and $lines[$lines.Count - 1] -eq 'Thank you for supporting my work!')
}

# Wszystko, co skrypt pisze we wpisie, jest po angielsku (jak w Chatt, Mysttic/Chatt#162): nazwa, opis, instrukcja
# i tekst posta bez polskich liter i polskiego cudzysłowu. Zwinięty changelog to kopia CHANGELOG.md, więc liczy się
# tylko jego nagłówek; nazwy właściwości i opcja Statusu należą do bazy
function Test-English($Page) {
    $texts = New-Object System.Collections.Generic.List[string]
    foreach ($part in @($Page.properties.Zadanie.title) + @($Page.properties.Description.rich_text)) { $texts.Add($part.text.content) }
    foreach ($block in @($Page.children)) {
        $texts.Add((Get-BlockText $block))
        if ($block.type -ne 'toggle') { foreach ($child in @(Get-Children $block)) { $texts.Add((Get-BlockText $child)) } }
    }
    $polish = @($texts | Where-Object { $_ -match '[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ„]' })
    Test-That 'wpis po angielsku, bez polskiego tekstu' ($polish.Count -eq 0)
    foreach ($line in $polish) { Write-Host "        $line" }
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
$api = "http://localhost:$port/v1"

try {
    $release300 = New-Release 'wydanie-3.0.0' '3.0.0'
    $link300 = 'https://github.com/Mysttic/tunnelbox/releases/tag/v3.0.0'
    $title300 = 'heading_3: Tunnelbox 3.0.0: FortiVPN 2 is now Tunnelbox'

    $before = $failures.Count
    $run = Invoke-PostBmc '3.0.0, podgląd z kalendarzem' @('-Version', '3.0.0', '-DryRun', '-ReleaseJson', $release300)
    Test-That 'bez ostrzeżenia' ($run.Output -notmatch '::warning::')
    Test-That 'dwa zapytania do bazy, bez zapisu' ($run.Requests.Count -eq 2 -and $run.Pages.Count -eq 0)
    Test-That 'Termin 3 dni po najpóźniejszym poście (2026-12-06)' ($run.Output -match 'Termin:\s+2026-12-09')
    Test-That 'nagłówek Notion-Version 2026-03-11' (@($run.Requests | Where-Object { $_.NotionVersion -ne '2026-03-11' }).Count -eq 0)
    Test-That 'token w nagłówku Authorization' (@($run.Requests | Where-Object { $_.Authorization -ne "Bearer $token" }).Count -eq 0)
    Test-That 'zapytania do tej bazy' (@($run.Requests | Where-Object { $_.Path -ne "/v1/data_sources/$dataSource/query" }).Count -eq 0)
    if ($run.Requests.Count -eq 2) {
        $query = $run.Requests[0].Body | ConvertFrom-Json
        $types = @($query.filter.and[0].or | ForEach-Object { '{0}={1}' -f $_.property, $_.select.equals })
        Test-That 'duplikat: Typ Post BMC albo Post BMC - Patch' (($types -join '; ') -eq 'Typ=Post BMC; Typ=Post BMC - Patch')
        $same = @($query.filter.and[1].or)
        Test-That 'duplikat: ten sam Link albo nazwa z numerem wersji' ($same.Count -eq 4 -and $same[0].url.equals -eq $link300 -and $same[1].title.equals -eq 'Post BMC: Tunnelbox 3.0.0' -and $same[2].title.starts_with -eq 'Tunnelbox 3.0.0:' -and $same[3].title.equals -eq 'Tunnelbox 3.0.0')
        $query = $run.Requests[1].Body | ConvertFrom-Json
        $types = @($query.filter.and[0].or | ForEach-Object { $_.select.equals })
        Test-That 'ostatni Termin: oba Typy postów, sortowanie malejąco' (($types -join '; ') -eq 'Post BMC; Post BMC - Patch' -and $query.sorts[0].property -eq 'Termin' -and $query.sorts[0].direction -eq 'descending')
    }
    Test-That 'podsumowanie: nazwa, Typ i opis wpisu' ($run.Summary.Contains('Zadanie:     Tunnelbox 3.0.0: FortiVPN 2 is now Tunnelbox') -and $run.Summary.Contains('Typ:         Post BMC') -and $run.Summary.Contains('Kind: Major. Visibility: Public. Category: Tunnelbox.'))
    Test-That 'podsumowanie: tytuł posta' ($run.Summary.Contains('### Tunnelbox 3.0.0: FortiVPN 2 is now Tunnelbox'))
    Test-That 'podsumowanie: Docker Hub' ($run.Summary.Contains('- The image on Docker Hub: hub.docker.com/r/programistticsolutions/tunnelbox'))
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc '3.0.0, zapis' @('-Version', '3.0.0', '-ReleaseJson', $release300)
    Test-That 'bez ostrzeżenia' ($run.Output -notmatch '::warning::')
    Test-That 'jeden zapis wpisu po dwóch zapytaniach' ($run.Requests.Count -eq 3 -and $run.Pages.Count -eq 1)
    Test-That 'log z adresem wpisu' ($run.Output.Contains('https://www.notion.so/atrapa-wpisu'))
    $page = Get-WrittenPage $run
    if ($page) {
        Test-That 'rodzic: data source z sekretu' ($page.parent.type -eq 'data_source_id' -and $page.parent.data_source_id -eq $dataSource)
        Test-That 'Zadanie: tytuł posta' ($page.properties.Zadanie.title[0].text.content -eq 'Tunnelbox 3.0.0: FortiVPN 2 is now Tunnelbox')
        Test-That 'Typ: Post BMC dla wersji głównej' ($page.properties.Typ.select.name -eq 'Post BMC')
        Test-That 'Status' ($page.properties.Status.status.name -eq 'Planowany')
        Test-That 'Termin' ($page.properties.Termin.date.start -eq '2026-12-09')
        Test-That 'Link' ($page.properties.Link.url -eq $link300)
        Test-That 'Description' ($page.properties.Description.rich_text[0].text.content -eq 'Kind: Major. Visibility: Public. Category: Tunnelbox.')
        $blocks = @($page.children)
        $text = Get-PageText $blocks
        Test-That 'ramka z instrukcją publikacji' ($blocks[0].type -eq 'callout' -and (Get-BlockText $blocks[0]) -eq 'Publishing instructions (do not copy)')
        $notes = Get-Notes $blocks
        Test-That 'instrukcja: widoczność, kategoria, zdjęcie, zasady tekstu' ($notes -contains 'Visibility: Public (Major version).' -and $notes -contains 'Category: Tunnelbox.' -and @($notes -like 'Picture:*').Count -eq 1 -and @($notes -like 'Text: plain English*Fortinet*').Count -eq 1)
        Test-That 'instrukcja: nic pominiętego' ($notes.Count -eq 4)
        Test-That 'nagłówek tekstu do skopiowania' ($text -contains 'heading_2: Text to copy')
        Test-English $page
        $at = [array]::IndexOf($text, $title300)
        Test-That 'tytuł z pierwszego wpisu, bez akapitu wstępu' ($at -ge 0 -and $text[$at + 1] -eq 'paragraph: What changed:')
        $changes = @(Get-Changes $text)
        $expected = 'FortiVPN 2 is now Tunnelbox', 'A new update channel', 'Ready-made images in a registry', 'Dependabot', "FortiVPN 2's downloads"
        Test-That 'What changed: 22 pogrubione początki wpisów' ($changes.Count -eq 22 -and @($expected | Where-Object { $changes -notcontains "bulleted_list_item: $_" }).Count -eq 0)
        Test-Download $blocks
        Test-PostClean $blocks
        $toggle = $blocks[$blocks.Count - 1]
        $full = Get-PageText (Get-Children $toggle)
        $code = @(Get-Children $toggle | ForEach-Object { $_.($_.type).rich_text } | Where-Object { $_.PSObject.Properties['annotations'] -and $_.annotations.PSObject.Properties['code'] -and $_.text.content -eq 'ghcr.io/mysttic/tunnelbox' })
        Test-That 'zwinięty pełny changelog: 26 bloków bez zmian, `kod` jako kod' ((Get-BlockText $toggle) -eq 'Full changelog' -and $full.Count -eq 26 -and $full -contains 'heading_3: Security' -and $code.Count -eq 1)
    }
    Test-That 'podsumowanie z adresem wpisu' ($run.Summary.Contains('https://www.notion.so/atrapa-wpisu'))
    Test-Run $run $before

    $before = $failures.Count
    $state.Existing = '[' + (New-PageJson 'https://www.notion.so/istniejacy-wpis' '2026-12-09') + ']'
    $run = Invoke-PostBmc 'drugi bieg dla tej samej wersji' @('-Version', '3.0.0', '-ReleaseJson', $release300)
    $state.Existing = '[]'
    Test-That 'tylko szukanie duplikatu, bez zapisu' ($run.Requests.Count -eq 1 -and $run.Pages.Count -eq 0)
    Test-That 'log i podsumowanie wskazują istniejący wpis' ($run.Output.Contains('https://www.notion.so/istniejacy-wpis') -and $run.Summary.Contains('Wersja 3.0.0 ma już wpis w kalendarzu'))
    Test-That 'bez ostrzeżenia' ($run.Output -notmatch '::warning::')
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'wydanie wstępne' @('-Version', '3.0.0', '-ReleaseJson', (New-Release 'wydanie-wstepne' '3.0.0' -Prerelease $true))
    Test-That 'bez zapytań do Notion' ($run.Requests.Count -eq 0)
    Test-That 'podsumowanie: wydanie wstępne' ($run.Summary.Contains('Wydanie v3.0.0 jest wstępne'))
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'szkic wydania' @('-Version', '3.0.0', '-ReleaseJson', (New-Release 'wydanie-szkic' '3.0.0' -Draft $true))
    Test-That 'bez zapytań do Notion' ($run.Requests.Count -eq 0)
    Test-That 'podsumowanie: szkic' ($run.Summary.Contains('Wydanie v3.0.0 jest szkicem'))
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'błąd serwera Notion' @('-Version', '3.0.0', '-ReleaseJson', $release300) 'blad'
    Test-That 'ostrzeżenie Actions z HTTP 500' ($run.Output -match '::warning::Szkic posta BMC o wersji 3\.0\.0 nie powsta.*Notion, .*HTTP 500')
    Test-That 'zdanie w podsumowaniu' ($run.Summary.Contains('nie powstał') -and $run.Summary.Contains('internal_server_error'))
    Test-That 'identyfikator bazy z komunikatu Notion zamaskowany' ($run.Output.Contains('Atrapa: baza *** nie odpowiada'))
    Test-That 'bez zapisu' ($run.Pages.Count -eq 0)
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'limit zapytań Notion' @('-Version', '3.0.0', '-ReleaseJson', $release300) 'limit'
    Test-That 'ponowienie po HTTP 429 i zapis' ($run.Requests.Count -eq 4 -and $run.Pages.Count -eq 1 -and $run.Output.Contains('HTTP 429'))
    Test-That 'bez ostrzeżenia' ($run.Output -notmatch '::warning::')
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'zapis bez sekretów' @('-Version', '3.0.0', '-ReleaseJson', $release300) 'ok' $false
    Test-That 'ostrzeżenie o sekretach' ($run.Output -match '::warning::.*NOTION_TOKEN')
    Test-That 'bez zapytań do Notion' ($run.Requests.Count -eq 0)
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'podgląd bez sekretów' @('-Version', '3.0.0', '-DryRun', '-ReleaseJson', $release300) 'ok' $false
    Test-That 'Termin jutro, bez kalendarza' ($run.Output -match 'Termin:\s+2026-11-27')
    Test-That 'bez zapytań i bez ostrzeżenia' ($run.Requests.Count -eq 0 -and $run.Output -notmatch '::warning::')
    Test-Run $run $before

    $before = $failures.Count
    $state.Calendar = '[' + (New-PageJson 'https://www.notion.so/stary' '2026-11-20') + ']'
    $run = Invoke-PostBmc 'kalendarz bez bliskich postów' @('-Version', '3.0.0', '-DryRun', '-ReleaseJson', $release300)
    Test-That 'Termin jutro' ($run.Output -match 'Termin:\s+2026-11-27')
    Test-Run $run $before

    $before = $failures.Count
    $state.Calendar = '[' + ((New-PageJson 'https://www.notion.so/a' '2026-12-06'), (New-PageJson 'https://www.notion.so/zakres' '2026-12-01' '2026-12-08') -join ',') + ']'
    $run = Invoke-PostBmc 'Termin z zakresem dni' @('-Version', '3.0.0', '-DryRun', '-ReleaseJson', $release300)
    $state.Calendar = $calendar
    Test-That 'Termin 3 dni po końcu zakresu (2026-12-08)' ($run.Output -match 'Termin:\s+2026-12-11')
    Test-Run $run $before

    $changelog = Join-Path $work 'CHANGELOG.md'
    Write-Utf8 $changelog ((
            '# Changelog', '', '## [3.1.0] - 2026-12-10', '',
            "Updates now come straight from the project's own releases (issue #20). Panels of 3.0.0",
            'still look in the old place. The panel reads `app/updates.py` now.',
            "Settings live in vault.enc as before. $disclaimer", '',
            '### Changed',
            "- **Updates come from the project's own releases** (issue #20). The panel asks GitHub.",
            '- **The [project page](https://programistticsolutions.com/tunnelbox/) links to',
            '  Docker Hub** (issues #21 and #22).', '',
            '## [3.0.1] - 2026-12-01', '',
            '### Fixed',
            '- **A tunnel that drops reconnects on its own** (issue #30). It waited for a click.',
            '- A gateway with a long realm name connects (#31). The name was cut.',
            '- **`TUNNELBOX_DATA` with spaces works** (issue #32).',
            '- **Release notes in PR #33 read better**.', '',
            '[3.1.0]: https://github.com/Mysttic/tunnelbox/compare/v3.0.1...v3.1.0',
            '[3.0.1]: https://github.com/Mysttic/tunnelbox/compare/v3.0.0...v3.0.1') -join "`n")

    $before = $failures.Count
    $run = Invoke-PostBmc 'próbna 3.1.0: wstęp z kodem, nazwą pliku i zdaniem o Fortinecie' @('-Version', '3.1.0', '-ReleaseJson', (New-Release 'wydanie-3.1.0' '3.1.0'), '-Changelog', $changelog)
    $page = Get-WrittenPage $run
    if ($page) {
        $blocks = @($page.children)
        $text = Get-PageText $blocks
        $notes = Get-Notes $blocks
        Test-That 'Description: Minor' ($page.properties.Description.rich_text[0].text.content -eq 'Kind: Minor. Visibility: Release Supporter and All Updates Supporter. Category: Tunnelbox.')
        Test-That 'Typ: Post BMC dla wersji X.Y.0' ($page.properties.Typ.select.name -eq 'Post BMC')
        Test-That 'instrukcja: Members only, dwa poziomy' ($notes -contains 'Visibility: Members only, the Release Supporter and All Updates Supporter tiers (Minor version).')
        Test-That 'tytuł posta bez issue, też w nazwie wpisu' ($text -contains "heading_3: Tunnelbox 3.1.0: Updates now come straight from the project's own releases" -and $page.properties.Zadanie.title[0].text.content -eq "Tunnelbox 3.1.0: Updates now come straight from the project's own releases")
        Test-That 'akapit wstępu bez issue, kodu, nazwy pliku i bez powtórzonego zdania o Fortinecie' ($text -contains "paragraph: Updates now come straight from the project's own releases. Panels of 3.0.0 still look in the old place.")
        $changes = @(Get-Changes $text)
        Test-That 'What changed: odnośnik jako sam tekst' ($changes.Count -eq 2 -and $changes -contains "bulleted_list_item: Updates come from the project's own releases" -and $changes -contains 'bulleted_list_item: The project page links to Docker Hub')
        Test-That 'instrukcja: zdanie z kodem i zdanie z nazwą pliku' ($notes -contains 'code: The panel reads app/updates.py now.' -and $notes -contains 'file name: Settings live in vault.enc as before.')
        Test-Download $blocks
        Test-PostClean $blocks
        Test-English $page
    }
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'próbna 3.0.1: bez wstępu, ostatnia część' @('-Version', '3.0.1', '-ReleaseJson', (New-Release 'wydanie-3.0.1' '3.0.1'), '-Changelog', $changelog)
    $page = Get-WrittenPage $run
    if ($page) {
        $blocks = @($page.children)
        $text = Get-PageText $blocks
        $notes = Get-Notes $blocks
        Test-That 'Description: Patch' ($page.properties.Description.rich_text[0].text.content -eq 'Kind: Patch. Visibility: All Updates Supporter. Category: Tunnelbox.')
        Test-That 'Typ: Post BMC - Patch dla wersji poprawkowej' ($page.properties.Typ.select.name -eq 'Post BMC - Patch')
        Test-That 'Zadanie: tytuł posta z pierwszego wpisu' ($page.properties.Zadanie.title[0].text.content -eq 'Tunnelbox 3.0.1: A tunnel that drops reconnects on its own')
        Test-That 'instrukcja: Members only, poziom All Updates Supporter' ($notes -contains 'Visibility: Members only, the All Updates Supporter tier (Patch version).')
        $at = [array]::IndexOf($text, 'heading_3: Tunnelbox 3.0.1: A tunnel that drops reconnects on its own')
        Test-That 'tytuł z pierwszego wpisu, bez akapitu wstępu' ($at -ge 0 -and $text[$at + 1] -eq 'paragraph: What changed:')
        $changes = @(Get-Changes $text)
        Test-That 'What changed: pogrubiony początek i pierwsze zdanie wpisu bez pogrubienia' ($changes.Count -eq 2 -and $changes -contains 'bulleted_list_item: A tunnel that drops reconnects on its own' -and $changes -contains 'bulleted_list_item: A gateway with a long realm name connects')
        Test-That 'instrukcja: zmienna i numer PR' ($notes -contains 'code: TUNNELBOX_DATA with spaces works' -and $notes -contains 'issue number: Release notes in PR #33 read better')
        $full = Get-PageText (Get-Children $blocks[-1])
        Test-That 'pełny changelog bez odnośników z dołu pliku' ($full.Count -eq 5 -and @($full -like '*compare/v3.0*').Count -eq 0)
        Test-Download $blocks
        Test-PostClean $blocks
        Test-English $page
    }
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'wersja bez części w CHANGELOG.md' @('-Version', '9.9.9', '-ReleaseJson', (New-Release 'wydanie-9.9.9' '9.9.9'))
    Test-That 'ostrzeżenie o braku części' ($run.Output -match '::warning::.*## \[9\.9\.9\]')
    Test-That 'bez zapytań do Notion' ($run.Requests.Count -eq 0)
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'zły numer wersji' @('-Version', '3.0', '-ReleaseJson', $release300)
    Test-That 'ostrzeżenie o postaci X.Y.Z' ($run.Output -match '::warning::.*X\.Y\.Z')
    Test-Run $run $before

    # Bez -ReleaseJson skrypt pyta gh o wydanie: tu dostaje je atrapa, więc test widzi każde takie pytanie
    $before = $failures.Count
    $run = Invoke-PostBmc 'wydanie bez -ReleaseJson: pytanie do atrapy gh' @('-Version', '3.0.0')
    Test-That 'atrapa gh dostała pytanie o wydanie v3.0.0' ((Test-Path -LiteralPath $ghLog) -and (Get-Content -LiteralPath $ghLog -Raw) -match 'release view v3\.0\.0')
    Test-That 'ostrzeżenie o błędzie gh' ($run.Output -match '::warning::.*gh release view v3\.0\.0')
    Test-That 'bez zapytań do Notion' ($run.Requests.Count -eq 0)
    Test-Run $run $before
    Remove-Item -LiteralPath $ghLog -ErrorAction SilentlyContinue

    # Droga wersji z issue #40: podgląd i wpis przy otwarciu PR-a wydania, ponowne otwarcie PR-a i bieg z wydania,
    # oba bez drugiego wpisu. Atrapa pamięta zapisane wpisy, jak kalendarz
    $state.Remember = $true
    $state.Created.Clear()
    $releaseUrl300 = 'https://github.com/Mysttic/tunnelbox/releases/tag/v3.0.0'

    $before = $failures.Count
    $run = Invoke-PostBmc 'PR wydania 3.0.0: podgląd przed wydaniem' @('-Version', '3.0.0', '-PullRequestUrl', $pullRequest, '-DryRun')
    Test-That 'bez ostrzeżenia' ($run.Output -notmatch '::warning::')
    Test-That 'dwa zapytania do bazy, bez zapisu' ($run.Requests.Count -eq 2 -and $run.Pages.Count -eq 0)
    Test-That 'Link: adres PR-a' ($run.Output -match ('Link:\s+' + [regex]::Escape($pullRequest)))
    Test-That 'podsumowanie: post po wydaniu' ($run.Summary.Contains('This entry was made when the release pull request opened, before the release.'))
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'PR wydania 3.0.0: wpis z zamknięcia wersji' @('-Version', '3.0.0', '-PullRequestUrl', $pullRequest)
    Test-That 'bez ostrzeżenia' ($run.Output -notmatch '::warning::')
    Test-That 'jeden zapis wpisu po dwóch zapytaniach' ($run.Requests.Count -eq 3 -and $run.Pages.Count -eq 1)
    if ($run.Requests.Count -ge 1) {
        $same = @(($run.Requests[0].Body | ConvertFrom-Json).filter.and[1].or)
        Test-That 'duplikat: adres PR-a, adres wydania z numeru albo nazwa z numerem wersji' ($same.Count -eq 5 -and $same[0].url.equals -eq $pullRequest -and $same[1].url.equals -eq $releaseUrl300 -and $same[2].title.equals -eq 'Post BMC: Tunnelbox 3.0.0' -and $same[3].title.starts_with -eq 'Tunnelbox 3.0.0:' -and $same[4].title.equals -eq 'Tunnelbox 3.0.0')
    }
    $page = Get-WrittenPage $run
    if ($page) {
        $blocks = @($page.children)
        $notes = Get-Notes $blocks
        Test-That 'Zadanie: tytuł posta, jak przy wydaniu' ($page.properties.Zadanie.title[0].text.content -eq 'Tunnelbox 3.0.0: FortiVPN 2 is now Tunnelbox')
        Test-That 'Link: adres PR-a' ($page.properties.Link.url -eq $pullRequest)
        Test-That 'Termin według tej samej reguły' ($page.properties.Termin.date.start -eq '2026-12-09')
        $note = @(Get-Children $blocks[0] | Where-Object { (Get-BlockText $_) -like 'This entry was made when the release pull request opened*' })
        Test-That 'instrukcja: post po wydaniu, z adresem wydania' ($notes.Count -eq 5 -and $note.Count -eq 1 -and (@(Get-LinkUrl $note[0]) -join ' ') -eq $releaseUrl300 -and (Get-BlockText $note[0]).Contains('move the entry to the day after the release'))
        Test-Download $blocks
        Test-PostClean $blocks
        Test-English $page
    }
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'PR wydania otwarty ponownie' @('-Version', '3.0.0', '-PullRequestUrl', $pullRequest)
    Test-That 'tylko szukanie duplikatu, bez drugiego wpisu' ($run.Requests.Count -eq 1 -and $run.Pages.Count -eq 0)
    Test-That 'podsumowanie: wpis już jest' ($run.Summary.Contains('Wersja 3.0.0 ma już wpis w kalendarzu'))
    Test-Run $run $before

    $before = $failures.Count
    $run = Invoke-PostBmc 'bieg z wydania po wpisie z zamknięcia' @('-Version', '3.0.0', '-ReleaseJson', $release300)
    Test-That 'wpis z zamknięcia znaleziony po nazwie, bez drugiego' ($run.Requests.Count -eq 1 -and $run.Pages.Count -eq 0 -and $run.Summary.Contains('ma już wpis w kalendarzu'))
    Test-That 'w kalendarzu jeden wpis tej wersji' ($state.Created.Count -eq 1)
    Test-Run $run $before

    # Autor może przeredagować tytuł po dwukropku i zmienić Link na adres posta w BMC, a wpisy sprzed tej zmiany mają
    # nazwę „Post BMC: Tunnelbox X.Y.Z”. Bieg z wydania znajduje wpis w obu przypadkach, a wpis 3.0.10 nie zastępuje 3.0.1
    $before = $failures.Count
    $state.Created[0].Title = 'Tunnelbox 3.0.0: Reworded by hand'
    $state.Created[0].Link = 'https://buymeacoffee.com/mysttic/tunnelbox-3-0-0'
    $run = Invoke-PostBmc 'bieg z wydania po przeredagowaniu tytułu i zmianie Linku' @('-Version', '3.0.0', '-ReleaseJson', $release300)
    Test-That 'wpis znaleziony po numerze wersji na początku nazwy' ($run.Requests.Count -eq 1 -and $run.Pages.Count -eq 0 -and $run.Summary.Contains('ma już wpis w kalendarzu'))
    Test-Run $run $before

    $before = $failures.Count
    $state.Created[0].Title = 'Post BMC: Tunnelbox 3.0.0'
    $run = Invoke-PostBmc 'bieg z wydania przy dawnej nazwie wpisu' @('-Version', '3.0.0', '-ReleaseJson', $release300)
    Test-That 'wpis znaleziony po dawnej nazwie' ($run.Requests.Count -eq 1 -and $run.Pages.Count -eq 0 -and $run.Summary.Contains('ma już wpis w kalendarzu'))
    Test-Run $run $before

    $before = $failures.Count
    $state.Created[0].Title = 'Tunnelbox 3.0.10: A later version'
    $run = Invoke-PostBmc 'wpis 3.0.10 w kalendarzu, bieg dla 3.0.1' @('-Version', '3.0.1', '-ReleaseJson', (New-Release 'wydanie-3.0.1' '3.0.1'), '-Changelog', $changelog)
    Test-That 'wpis 3.0.10 nie jest wpisem 3.0.1' ($run.Pages.Count -eq 1)
    Test-Run $run $before

    Test-That 'wpis przed wydaniem nie pyta GitHuba (atrapa gh bez wywołań)' (-not (Test-Path -LiteralPath $ghLog))
    $state.Remember = $false
    $state.Created.Clear()

    $before = $failures.Count
    $run = Invoke-PostBmc 'PR wydania: adres bez https' @('-Version', '3.0.0', '-PullRequestUrl', 'http://github.com/Mysttic/tunnelbox/pull/50')
    Test-That 'ostrzeżenie o adresie PR-a' ($run.Output -match '::warning::.*adres PR-a wydania musi zaczynać się od https://')
    Test-That 'bez zapytań do Notion' ($run.Requests.Count -eq 0)
    Test-Run $run $before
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
