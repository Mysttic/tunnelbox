# Tunnelbox: szybkie łączenie RDP dla instalacji z rejestru (docker compose).
#
# Przy tej instalacji nie ma start.bat, a kontener nie sięga do rejestru Windows, więc
# protokołu tunnelbox-rdp:// nie ma kto zarejestrować. Panel podaje ten skrypt pod
# /api/fast-rdp/setup.ps1, z helperem rdp-launcher.ps1 wklejonym w miejsce znacznika
# (base64, żeby dojechał bajt w bajt z BOM), i podpowiada jednorazowe polecenie:
#   irm http://127.0.0.1:25263/api/fast-rdp/setup.ps1 | iex
#
# Robi to samo co Enable-FastRdp w start.ps1: kopiuje helper do %LOCALAPPDATA%\Tunnelbox
# i rejestruje protokół w HKCU, bez uprawnień administratora. Polecenie w rejestrze jest
# identyczne jak ze start.ps1, więc późniejsza instalacja z paczki ZIP niczego nie zmienia.
#
# Całość w bloku skryptu: przez iex działa w sesji użytkownika, a tak zmienne
# i $ErrorActionPreference nie zostają w jego konsoli.

& {
    $ErrorActionPreference = 'Stop'

    if ($env:OS -ne 'Windows_NT') {
        Write-Host 'Fast RDP connect is for Windows only.' -ForegroundColor Yellow
        return
    }

    try {
        $dir = Join-Path $env:LOCALAPPDATA 'Tunnelbox'
        $dest = Join-Path $dir 'rdp-launcher.ps1'
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        [System.IO.File]::WriteAllBytes($dest, [Convert]::FromBase64String('__RDP_LAUNCHER_BASE64__'))

        $psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $command = "`"$psExe`" -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$dest`" `"%1`""

        $key = "HKCU:\Software\Classes\tunnelbox-rdp"
        $cmdKey = Join-Path $key 'shell\open\command'
        New-Item -Path $cmdKey -Force | Out-Null
        Set-ItemProperty -Path $key -Name '(default)' -Value 'URL:Tunnelbox RDP'
        Set-ItemProperty -Path $key -Name 'URL Protocol' -Value ''
        Set-ItemProperty -Path $cmdKey -Name '(default)' -Value $command
    } catch {
        Write-Host "Could not set up fast RDP connect: $($_.Exception.Message)" -ForegroundColor Red
        return
    }

    Write-Host 'Fast RDP connect is on: "Connect over RDP" in the panel now opens Remote Desktop.' -ForegroundColor Green
}
