<#
.SYNOPSIS
    Uruchamia testowy Home Assistant z integracją SzychTech EMS w GitHub
    Codespaces i otwiera go w przeglądarce pod adresem http://localhost:8123.

.DESCRIPTION
    1. Znajduje Codespace repozytorium (albo go tworzy) i w razie potrzeby budzi.
    2. Aktualizuje kod w Codespace (git pull) i uruchamia Home Assistant.
    3. Czeka, aż Home Assistant odpowie.
    4. Zestawia tunel 8123 -> localhost:8123 i otwiera przeglądarkę.
    Okno musi zostać otwarte - to ono utrzymuje tunel. Po zerwaniu tunel
    zestawia się ponownie (np. po restarcie Home Assistant z UI).

    Wymaga GitHub CLI (gh) zalogowanego z uprawnieniem "codespace".
#>
param(
    [string]$Repo = 'szychtechkontakt-cmyk/szychtech-ems',
    [int]$Port = 8123
)

$ErrorActionPreference = 'Stop'
$Host.UI.RawUI.WindowTitle = 'SzychTech EMS - Home Assistant (nie zamykaj)'

$gh = (Get-Command gh -ErrorAction SilentlyContinue).Source
if (-not $gh) { $gh = 'C:\Program Files\GitHub CLI\gh.exe' }
if (-not (Test-Path $gh)) { throw 'Nie znaleziono GitHub CLI (gh). Zainstaluj: winget install GitHub.cli' }

$workDir = Join-Path $env:TEMP 'szychtech-ems-launcher'
New-Item -ItemType Directory -Force -Path $workDir | Out-Null

function Write-Step([string]$Text) {
    Write-Host ("[{0:HH:mm:ss}] {1}" -f (Get-Date), $Text) -ForegroundColor Cyan
}

function Invoke-Remote([string]$Name, [string]$Script, [int]$TimeoutSec = 60) {
    # Skrypt bash przekazywany w base64 - odporny na cytowanie w Windows.
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($Script -replace "`r", '')))
    $out = Join-Path $workDir 'out.txt'
    $err = Join-Path $workDir 'err.txt'
    $p = Start-Process -FilePath $gh -NoNewWindow -PassThru `
        -ArgumentList 'codespace', 'ssh', '-c', $Name, '--', "echo $b64 | base64 -d | bash" `
        -RedirectStandardOutput $out -RedirectStandardError $err
    if (-not $p.WaitForExit($TimeoutSec * 1000)) {
        $p.Kill()
        return ''
    }
    return (Get-Content $out -Raw -ErrorAction SilentlyContinue)
}

function Get-Codespace {
    $list = & $gh codespace list -R $Repo --json name,state | ConvertFrom-Json
    return $list | Select-Object -First 1
}

# 1. Codespace
$cs = Get-Codespace
if (-not $cs) {
    Write-Step 'Brak Codespace - tworzę nowy (pierwsza instalacja HA trwa ok. 10 minut)...'
    & $gh codespace create -R $Repo -b main -m basicLinux32gb --idle-timeout 30m `
        --display-name 'SzychTech EMS - Home Assistant' | Out-Null
    $cs = Get-Codespace
}
$name = $cs.name
Write-Step "Codespace: $name (stan: $($cs.state)). Budzę i aktualizuję kod..."
Invoke-Remote $name 'cd /workspaces/szychtech-ems && git pull -q --ff-only || true' 300 | Out-Null

# 2-3. Home Assistant
$check = @'
cd /workspaces/szychtech-ems
bash scripts/start-background >/dev/null 2>&1 || true
code=$(timeout 8 curl -s -o /dev/null -w '%{http_code}' http://localhost:8123/)
echo "HTTP=$code"
echo "SETUP=$(tail -n 1 /tmp/ha-setup.log 2>/dev/null | cut -c1-90)"
'@

function Wait-HomeAssistant([int]$Minutes = 25) {
    $deadline = (Get-Date).AddMinutes($Minutes)
    while ((Get-Date) -lt $deadline) {
        $r = Invoke-Remote $name $check 60
        if ($r -match 'HTTP=(200|302)') { return $true }
        $setup = if ($r -match 'SETUP=(.*)') { $Matches[1].Trim() } else { '' }
        Write-Step "Home Assistant jeszcze startuje... $setup"
        Start-Sleep -Seconds 15
    }
    return $false
}

Write-Step 'Czekam na Home Assistant...'
if (-not (Wait-HomeAssistant)) {
    Write-Host 'Home Assistant nie wystartował w 25 minut. Napisz do KreionAI: "HA nie startuje".' -ForegroundColor Red
    Read-Host 'Enter zamyka okno'
    exit 1
}

# 4. Tunel + przeglądarka
function Stop-OldForwards {
    # Stare tunele trzymałyby port i blokowały nowy ("bind: Only one usage").
    Get-CimInstance Win32_Process -Filter "Name = 'gh.exe'" |
        Where-Object { $_.CommandLine -match 'ports forward' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Test-LocalHa {
    try {
        $resp = Invoke-WebRequest "http://localhost:$Port/" -UseBasicParsing -TimeoutSec 8
        return ($resp.StatusCode -eq 200)
    } catch {
        return $false
    }
}

$browserOpened = $false
try {
    while ($true) {
        Stop-OldForwards
        Write-Step "Zestawiam tunel: http://localhost:$Port"
        $fwd = Start-Process -FilePath $gh -NoNewWindow -PassThru `
            -ArgumentList 'codespace', 'ports', 'forward', "${Port}:8123", '-c', $name
        $ok = $false
        for ($i = 0; $i -lt 30 -and -not $fwd.HasExited; $i++) {
            if (Test-LocalHa) { $ok = $true; break }
            Start-Sleep -Seconds 1
        }
        if ($ok) {
            if (-not $browserOpened) {
                Start-Process "http://localhost:$Port/"
                $browserOpened = $true
            }
            Write-Host ''
            Write-Host "Home Assistant: http://localhost:$Port" -ForegroundColor Green
            Write-Host 'NIE ZAMYKAJ tego okna - utrzymuje połączenie z Home Assistant.' -ForegroundColor Yellow
            Write-Host 'Zamknięcie okna rozłącza podgląd (Codespace wyłączy się sam po 30 min bezczynności).'
            # Nadzór: tunel uznajemy za zerwany dopiero po 3 kolejnych porażkach.
            $failures = 0
            while (-not $fwd.HasExited -and $failures -lt 3) {
                Start-Sleep -Seconds 10
                if (Test-LocalHa) { $failures = 0 } else { $failures++ }
            }
        }
        Write-Step 'Połączenie z Home Assistant zerwane - łączę ponownie...'
        Stop-OldForwards
        Start-Sleep -Seconds 5
        if (-not (Wait-HomeAssistant 10)) {
            Write-Host 'Home Assistant nie odpowiada. Uruchom skrót ponownie.' -ForegroundColor Red
            Read-Host 'Enter zamyka okno'
            exit 1
        }
    }
} finally {
    # Zamknięcie okna lub Ctrl+C: nie zostawiamy osieroconego tunelu.
    Stop-OldForwards
}
