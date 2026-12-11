<#
.SYNOPSIS
    Test skryptu konfiguracji szybkiego RDP (fast-rdp-setup.ps1), który panel podaje instalacji z rejestru.

.DESCRIPTION
    Składa skrypt tak jak panel (GET /api/fast-rdp/setup.ps1): w miejsce znacznika wkleja helper
    rdp-launcher.ps1 w base64. Uruchamia go w osobnym procesie tego samego PowerShella (w CI Windows
    PowerShell 5.1, jak u użytkowników) przez Invoke-Expression, jak polecenie „irm … | iex”, z LOCALAPPDATA
    w katalogu tymczasowym. Sprawdza, że helper leży w %LOCALAPPDATA%\Tunnelbox bajt w bajt, że wpis
    protokołu tunnelbox-rdp:// w HKCU jest taki sam jak ze start.ps1, że skrypt nie zostawia w sesji
    użytkownika zmiennych ani zmienionego $ErrorActionPreference i że drugie uruchomienie niczego nie psuje.
    Na koniec uruchamia zarejestrowane polecenie z adresem jak z panelu, z helperem w trybie
    diagnostycznym (TUNNELBOX_RDP_TEST=1), więc pulpit zdalny się nie otwiera.

    Wpis protokołu, który był w rejestrze przed testem, wraca na miejsce. Kończy się kodem 1, gdy któreś
    sprawdzenie nie przejdzie.

.EXAMPLE
    powershell -File packaging\fast-rdp-setup-test.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$shell = (Get-Process -Id $PID).Path
$launcher = Join-Path $PSScriptRoot 'rdp-launcher.ps1'
$template = Join-Path $PSScriptRoot 'fast-rdp-setup.ps1'
$work = Join-Path ([System.IO.Path]::GetTempPath()) "fast-rdp-setup-test-$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory -Path $work | Out-Null
$failures = New-Object System.Collections.Generic.List[string]

$key = 'HKCU:\Software\Classes\tunnelbox-rdp'
$cmdKey = Join-Path $key 'shell\open\command'
$savedLocalAppData = $env:LOCALAPPDATA

# Wartość z rejestru albo $null, gdy jej nie ma (StrictMode nie pozwala sięgać po brakującą właściwość)
function Get-RegistryValue([string]$Path, [string]$Name) {
    try { return Get-ItemPropertyValue -LiteralPath $Path -Name $Name -ErrorAction Stop } catch { return $null }
}

$savedCommand = Get-RegistryValue $cmdKey '(default)'

function Test-That([string]$Name, [bool]$Condition) {
    if ($Condition) { Write-Host "  OK    $Name" }
    else {
        Write-Host "  BŁĄD  $Name"
        $failures.Add($Name)
    }
}

# Skrypt tak, jak podaje go panel: bez BOM, helper w base64 w miejscu znacznika
$encoded = [Convert]::ToBase64String([System.IO.File]::ReadAllBytes($launcher))
$script = [System.IO.File]::ReadAllText($template, [System.Text.Encoding]::UTF8).TrimStart([char]0xFEFF)
$served = Join-Path $work 'setup.ps1'
[System.IO.File]::WriteAllText($served, $script.Replace('__RDP_LAUNCHER_BASE64__', $encoded), (New-Object System.Text.UTF8Encoding $false))

# „irm … | iex” w nowej sesji; po nim sesja wypisuje, czy coś w niej zostało
$runner = Join-Path $work 'runner.ps1'
$runnerText = @'
param([string]$Served)
$ErrorActionPreference = 'Continue'
Invoke-Expression ([System.IO.File]::ReadAllText($Served, [System.Text.Encoding]::UTF8))
$left = @('dir', 'dest', 'psExe', 'command', 'key', 'cmdKey' | Where-Object { Get-Variable -Name $_ -ErrorAction SilentlyContinue })
Write-Host "EAP=$ErrorActionPreference"
Write-Host "LEFT=$($left -join ',')"
'@
[System.IO.File]::WriteAllText($runner, $runnerText, (New-Object System.Text.UTF8Encoding $true))

try {
    $env:LOCALAPPDATA = Join-Path $work 'LocalAppData'
    New-Item -ItemType Directory -Path $env:LOCALAPPDATA | Out-Null
    $dest = Join-Path $env:LOCALAPPDATA 'Tunnelbox\rdp-launcher.ps1'
    $psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $expected = "`"$psExe`" -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$dest`" `"%1`""

    foreach ($round in 'pierwsze uruchomienie', 'drugie uruchomienie') {
        Write-Host $round
        $output = (& $shell -NoProfile -ExecutionPolicy Bypass -File $runner -Served $served 2>&1 | Out-String)
        Test-That 'komunikat o włączeniu' ($output.Contains('Fast RDP connect is on'))
        Test-That 'sesja użytkownika bez zmienionego $ErrorActionPreference' ($output.Contains('EAP=Continue'))
        Test-That 'sesja użytkownika bez nowych zmiennych' ($output -match '(?m)^LEFT=\s*$')
        Test-That 'helper bajt w bajt w %LOCALAPPDATA%\Tunnelbox' ((Test-Path -LiteralPath $dest) -and
            (Get-FileHash -LiteralPath $dest).Hash -eq (Get-FileHash -LiteralPath $launcher).Hash)
        Test-That 'polecenie protokołu takie jak ze start.ps1' ((Get-RegistryValue $cmdKey '(default)') -eq $expected)
        Test-That 'klucz opisany jako protokół URL' ((Get-RegistryValue $key '(default)') -eq 'URL:Tunnelbox RDP' -and
            (Get-RegistryValue $key 'URL Protocol') -eq '')
        if ($failures.Count) { Write-Host $output }
    }

    Write-Host 'kliknięcie w panelu (helper w trybie diagnostycznym)'
    $env:TUNNELBOX_RDP_TEST = '1'
    $url = 'tunnelbox-rdp://connect?host=127.0.0.2&port=13391&name=Klient+Alfa+-+Serwer+RDP'
    # jak Windows: program z początku polecenia, reszta z adresem w miejscu %1 jako argumenty
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $psExe
    $info.Arguments = $expected.Substring($psExe.Length + 2).Trim().Replace('%1', $url)
    $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $process = [System.Diagnostics.Process]::Start($info)
    $click = $process.StandardOutput.ReadToEnd() + $process.StandardError.ReadToEnd()
    $process.WaitForExit()
    Test-That 'helper z rejestru uruchamia mstsc /v:127.0.0.2:13391' ($click.Contains('OK: mstsc.exe /v:127.0.0.2:13391'))
    if (-not $click.Contains('OK:')) { Write-Host $click }
}
finally {
    $env:TUNNELBOX_RDP_TEST = $null
    $env:LOCALAPPDATA = $savedLocalAppData
    if ($savedCommand) {
        Set-ItemProperty -Path $cmdKey -Name '(default)' -Value $savedCommand
    } else {
        Remove-Item -Path $key -Recurse -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -LiteralPath $work -Recurse -Force
}

if ($failures.Count) {
    Write-Host "Nie przeszło: $($failures.Count) ($($failures -join '; '))."
    exit 1
}
Write-Host 'Wszystkie sprawdzenia przeszły.'
exit 0
