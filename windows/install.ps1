# Installer für die timeBuzzer-Zeiterfassung (Windows)
#
# Aufruf: Doppelklick auf "Installieren.cmd" (startet dieses Skript).
# Macht:  1. Python 3.12 suchen, sonst für den Benutzer installieren (ohne Adminrechte)
#         2. Python-Umgebung unter %LOCALAPPDATA%\buzzer_zep\venv mit allen Paketen
#         3. Programm in den Zielordner kopieren (Standard: %USERPROFILE%\Zeiterfassung)
#         4. config.json anlegen (nur wenn noch keine da ist)
#         5. Startmenü-Einträge und auf Wunsch Autostart
#         6. auf Wunsch den timeBuzzer anlernen
# Erneut ausführen = Update. Eigene Daten (config.json, projects.json, buchungen.csv, ...) bleiben.
#
# Programmdateien: aus dem Ordner, in dem dieses Skript liegt (bzw. dessen übergeordnetem Ordner);
# fehlen sie dort, wird der aktuelle Stand von GitHub geladen.

param(
    [string]$Ziel = "",                 # Programmordner (sonst Abfrage, Standard %USERPROFILE%\Zeiterfassung)
    [string]$VenvDir = "",              # nur für Tests; Standard %LOCALAPPDATA%\buzzer_zep\venv
    [switch]$KeineVerknuepfungen,       # keine Startmenü-/Autostart-Einträge
    [switch]$OhneFragen,                # alle Fragen mit dem Standard beantworten
    [switch]$NichtStarten               # am Ende nicht starten
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"          # Invoke-WebRequest ist sonst sehr langsam
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Host.UI.RawUI.WindowTitle = "Zeiterfassung – Installation"

$RepoZip   = "https://github.com/assax11/buzzer_zep/archive/refs/heads/main.zip"
$PyVersion = "3.12.10"                            # letzte 3.12 mit Windows-Installer
$PyUrl     = "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-amd64.exe"
$AppFiles  = @("buzzer_zep.py", "knopf.py", "config.example.json", "README.md", "CHANGELOG.md")
$WinFiles  = @("buzzer_start.vbs", "buzzer_stop.vbs")

function Schritt($t) { Write-Host ""; Write-Host "==> $t" -ForegroundColor Cyan }
function Info($t)    { Write-Host "    $t" }
function Warnung($t) { Write-Host "    ! $t" -ForegroundColor Yellow }
function Fehler($t)  {
    Write-Host ""; Write-Host "FEHLER: $t" -ForegroundColor Red
    if (-not $OhneFragen) { Read-Host "Enter zum Schließen" | Out-Null }
    exit 1
}
function Frage($text, $standard) {
    if ($OhneFragen) { return $standard }
    $a = Read-Host "$text [$standard]"
    if ([string]::IsNullOrWhiteSpace($a)) { return $standard }
    return $a.Trim()
}
function Ja($text, [bool]$standard) {
    $s = if ($standard) { "J" } else { "n" }
    return (Frage "$text (j/n)" $s) -match '^[jJyY]'
}

Write-Host "Zeiterfassung (timeBuzzer / ZEP) – Installation" -ForegroundColor Green
Write-Host "Es werden keine Administratorrechte benötigt."

# ---------------------------------------------------------------- Programmdateien finden
Schritt "Programmdateien"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$src = $null
foreach ($d in @($here, (Split-Path -Parent $here))) {
    if ($d -and (Test-Path (Join-Path $d "buzzer_zep.py"))) { $src = $d; break }
}
$tmp = Join-Path $env:TEMP ("buzzer_setup_" + [guid]::NewGuid().ToString("N").Substring(0, 8))
if ($src) {
    Info "aus $src"
} else {
    Info "lade den aktuellen Stand von GitHub ..."
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        Invoke-WebRequest -Uri $RepoZip -OutFile "$tmp\main.zip" -UseBasicParsing
        Expand-Archive "$tmp\main.zip" -DestinationPath $tmp
    } catch { Fehler "Download von GitHub fehlgeschlagen: $($_.Exception.Message)" }
    $src = (Get-ChildItem $tmp -Directory | Select-Object -First 1).FullName
}
function Quelle($name) {
    foreach ($p in @((Join-Path $src $name), (Join-Path $src "windows\$name"), (Join-Path $here $name))) {
        if (Test-Path $p) { return $p }
    }
    return $null
}
foreach ($f in $AppFiles + $WinFiles + @("requirements.txt")) {
    if (-not (Quelle $f)) { Fehler "Datei fehlt im Installationspaket: $f" }
}

# ---------------------------------------------------------------- Python 3.12
Schritt "Python 3.12"
function PyOk($exe) {
    if (-not $exe -or -not (Test-Path $exe)) { return $false }
    try {
        $v = & $exe -c "import sys, tkinter; print('%d.%d' % sys.version_info[:2])" 2>$null
        return ($LASTEXITCODE -eq 0 -and "$v".Trim() -eq "3.12")
    } catch { return $false }
}
function FindePython {
    $c = @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
           "$env:ProgramFiles\Python312\python.exe")
    try {
        $p = & py -3.12 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $p) { $c = @("$p".Trim()) + $c }
    } catch {}
    foreach ($e in $c) { if (PyOk $e) { return $e } }
    return $null
}
$py = FindePython
if ($py) {
    Info "gefunden: $py"
} else {
    Info "nicht gefunden – wird für diesen Benutzer installiert (ca. 25 MB) ..."
    $ok = $false
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Info "über winget ..."
        try {
            & winget install --id Python.Python.3.12 -e --scope user --silent `
                --accept-package-agreements --accept-source-agreements | Out-Host
        } catch {}
        $py = FindePython; $ok = [bool]$py
    }
    if (-not $ok) {
        Info "über python.org ..."
        if (-not (Test-Path $tmp)) { New-Item -ItemType Directory -Path $tmp | Out-Null }
        $exe = Join-Path $tmp "python-setup.exe"
        try { Invoke-WebRequest -Uri $PyUrl -OutFile $exe -UseBasicParsing }
        catch { Fehler "Python-Download fehlgeschlagen: $($_.Exception.Message)" }
        $pyargs = "/quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 " +
                "Include_tcltk=1 Include_pip=1 Shortcuts=0 Include_doc=0"
        $p = Start-Process -FilePath $exe -ArgumentList $pyargs -Wait -PassThru
        if ($p.ExitCode -ne 0) { Fehler "Python-Installation fehlgeschlagen (Code $($p.ExitCode))." }
        $py = FindePython
    }
    if (-not $py) { Fehler "Python 3.12 wurde installiert, aber nicht gefunden." }
    Info "installiert: $py"
}

# ---------------------------------------------------------------- Zielordner
Schritt "Programmordner"
if (-not $Ziel) {
    $Ziel = Frage "Wohin soll die Zeiterfassung installiert werden?" "$env:USERPROFILE\Zeiterfassung"
}
$Ziel = [Environment]::ExpandEnvironmentVariables($Ziel)
if ($Ziel -match 'OneDrive') {
    Warnung "OneDrive-Ordner: OneDrive setzt Programmdateien gelegentlich auf ältere Stände zurück."
    Warnung "Empfohlen ist ein Ordner außerhalb von OneDrive."
}
New-Item -ItemType Directory -Force -Path $Ziel | Out-Null
Info $Ziel

# Läuft das Programm schon? Dann vor dem Kopieren beenden (laufende Erfassung bleibt gespeichert).
$laufend = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
             Where-Object { $_.CommandLine -like "*buzzer_zep.py*" })
if ($laufend.Count) {
    Info "beende die laufende Zeiterfassung (eine laufende Erfassung bleibt gespeichert) ..."
    $laufend | ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force } catch {} }
    Start-Sleep -Milliseconds 800
}

# ---------------------------------------------------------------- Python-Umgebung + Pakete
Schritt "Python-Umgebung und Pakete"
if (-not $VenvDir) { $VenvDir = "$env:LOCALAPPDATA\buzzer_zep\venv" }
$vpy = Join-Path $VenvDir "Scripts\python.exe"
if ((Test-Path $vpy) -and -not (PyOk $vpy)) {
    Info "vorhandene Umgebung passt nicht (keine Python 3.12) – wird neu angelegt"
    Remove-Item -Recurse -Force $VenvDir
}
if (-not (Test-Path $vpy)) {
    Info "lege $VenvDir an ..."
    & $py -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { Fehler "Python-Umgebung konnte nicht angelegt werden." }
}
Info "aktualisiere pip ..."
& $vpy -m pip install --disable-pip-version-check -q --upgrade pip | Out-Host
# requirements.txt ohne pynput (nur Linux)
$req = Join-Path $tmp "requirements-win.txt"
if (-not (Test-Path $tmp)) { New-Item -ItemType Directory -Path $tmp | Out-Null }
Get-Content (Quelle "requirements.txt") | Where-Object { $_ -notmatch '^\s*pynput' } |
    Set-Content -Encoding ASCII $req
Info "installiere Pakete (mido, python-rtmidi, playwright, pillow, pyserial) ..."
& $vpy -m pip install --disable-pip-version-check -q --upgrade -r $req | Out-Host
if ($LASTEXITCODE -ne 0) { Fehler "Pakete konnten nicht installiert werden (Internet/Proxy?)." }
Info "fertig"

# ---------------------------------------------------------------- Programm kopieren
Schritt "Programm kopieren"
foreach ($f in $AppFiles + $WinFiles) {
    Copy-Item -Force (Quelle $f) (Join-Path $Ziel $f)
    Unblock-File (Join-Path $Ziel $f) -ErrorAction SilentlyContinue   # Internet-Markierung entfernen
}
Info ("kopiert: " + (($AppFiles + $WinFiles) -join ", "))
$cfg = Join-Path $Ziel "config.json"
if (Test-Path $cfg) {
    Info "config.json vorhanden – bleibt unverändert"
} else {
    Copy-Item (Join-Path $Ziel "config.example.json") $cfg
    Info "config.json angelegt (aus config.example.json)"
}

# ---------------------------------------------------------------- Verknüpfungen
$wscript = "$env:WINDIR\System32\wscript.exe"
$start = Join-Path $Ziel "buzzer_start.vbs"
$stop  = Join-Path $Ziel "buzzer_stop.vbs"
if (-not $KeineVerknuepfungen) {
    Schritt "Startmenü und Autostart"
    $ws = New-Object -ComObject WScript.Shell
    function Link($pfad, $exe, $argumente, $beschreibung, $icon) {
        $l = $ws.CreateShortcut($pfad)
        $l.TargetPath = $exe; $l.Arguments = $argumente; $l.WorkingDirectory = $Ziel
        $l.Description = $beschreibung
        if ($icon) { $l.IconLocation = $icon }
        $l.Save()
    }
    $menu = Join-Path ([Environment]::GetFolderPath("Programs")) "Zeiterfassung"
    New-Item -ItemType Directory -Force -Path $menu | Out-Null
    Link "$menu\Zeiterfassung starten.lnk" $wscript "`"$start`"" "Zeiterfassung im Hintergrund starten" "$env:WINDIR\System32\shell32.dll,265"
    Link "$menu\Zeiterfassung beenden.lnk" $wscript "`"$stop`"" "Zeiterfassung beenden" "$env:WINDIR\System32\shell32.dll,131"
    Link "$menu\Zeiterfassung – Ordner.lnk" "$env:WINDIR\explorer.exe" "`"$Ziel`"" "Programm- und Datenordner" ""
    Info "Startmenü: Ordner „Zeiterfassung“"
    $auto = Join-Path ([Environment]::GetFolderPath("Startup")) "Zeiterfassung.lnk"
    if (Ja "Beim Anmelden automatisch starten?" $true) {
        Link $auto $wscript "`"$start`"" "Zeiterfassung im Hintergrund starten" "$env:WINDIR\System32\shell32.dll,265"
        Info "Autostart eingerichtet"
    } elseif (Test-Path $auto) {
        Remove-Item $auto; Info "Autostart entfernt"
    }
}

# ---------------------------------------------------------------- timeBuzzer anlernen
$conf = Get-Content $cfg -Raw -Encoding UTF8
if ($conf -notmatch '"button"\s*:') {
    Schritt "Hardware"
    Info "Ohne Hardware: F10 drückt den Knopf (Taste in config.json unter ""hotkey"")."
    Info "Drehknopf mit Display: einfach anstecken, kein Anlernen nötig."
    if (Ja "Ist ein timeBuzzer angeschlossen, der jetzt angelernt werden soll?" $false) {
        Info "Hersteller-App des timeBuzzers vorher beenden. Danach den Anweisungen folgen."
        Push-Location $Ziel
        & $vpy (Join-Path $Ziel "buzzer_zep.py") --learn
        Pop-Location
    }
}

if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }

# ---------------------------------------------------------------- fertig
Schritt "Fertig"
Info "Programm und Daten:  $Ziel"
Info "Starten/Beenden:     Startmenü → Zeiterfassung (oder buzzer_start.vbs / buzzer_stop.vbs)"
Info "Projekte:            kommen aus ZEP: zweimal schnell F10 (bzw. Knopf) = Übersicht,"
Info "                     dort „⇪ An ZEP“ → „Projekte & Budgets aktualisieren“. Im Browserfenster"
Info "                     einmal selbst bei ZEP anmelden – das Programm merkt sich die Anmeldung."
Info "Einstellungen:       config.json (Beschreibung in README.md)"
if (-not $NichtStarten -and (Ja "Zeiterfassung jetzt starten?" $true)) {
    Start-Process $wscript -ArgumentList "`"$start`""
    Info "gestartet"
}
if (-not $OhneFragen) { Read-Host "Enter zum Schließen" | Out-Null }
