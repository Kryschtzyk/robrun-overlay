# RobRun-Overlay installieren oder reparieren (Windows 10/11, 64 Bit). Keine Administratorrechte noetig.
#   irm https://raw.githubusercontent.com/Kryschtzyk/robrun-overlay/test/install-test.ps1 | iex
# Alles liegt danach in  %LOCALAPPDATA%\RobRun-Overlay . Vorhandene Daten (Lager, Einstellungen) bleiben erhalten.
& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'
    $kanal = 'test'
    $name = 'RobRun-Overlay-Test'
    $basis = "https://raw.githubusercontent.com/Kryschtzyk/robrun-overlay/$kanal"
    $pyUrl = 'https://github.com/astral-sh/python-build-standalone/releases/download/20251014/cpython-3.12.12%2B20251014-x86_64-pc-windows-msvc-install_only_stripped.tar.gz'
    $pySha = '3c8b9b10a933909c98b9916297e2093b24a9c2abaa23df1c2622c2bfe052cb94'
    $laufzeit = '1'
    $ziel = Join-Path $env:LOCALAPPDATA $name
    $py = Join-Path $ziel 'python\python.exe'
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ('robrun-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
    function Schritt($t) { Write-Host ''; Write-Host "> $t" -ForegroundColor Green }
    function Laden($url, $datei) {
        for ($n = 1; ; $n++) {
            try { Invoke-WebRequest $url -OutFile $datei -UseBasicParsing; return }
            catch { if ($n -ge 5) { throw "Download fehlgeschlagen ($($_.Exception.Message))" }; Start-Sleep (3 * $n) }
        }
    }
    function Beenden($ordner) {
        Get-Process pythonw, python -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($ordner + '\', 'OrdinalIgnoreCase') } | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 700
    }
    try {
        Write-Host $name -ForegroundColor Cyan
        if (-not [Environment]::Is64BitOperatingSystem) { throw 'Es wird ein 64-Bit-Windows gebraucht.' }
        if (-not (Get-Command tar.exe -ErrorAction SilentlyContinue)) { throw 'Windows ist zu alt (tar.exe fehlt). Bitte Windows Update ausfuehren.' }
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        New-Item -ItemType Directory -Force $tmp, $ziel, (Join-Path $ziel 'data') | Out-Null
        Beenden $ziel
        if ($kanal -ne 'main') { Set-Content (Join-Path $ziel 'kanal.txt') $kanal -Encoding ASCII; Beenden (Join-Path $env:LOCALAPPDATA 'RobRun-Overlay') }

        # Daten aus einer frueheren ZIP-Version uebernehmen (nur kopieren, der alte Ordner bleibt unveraendert)
        $daten = Join-Path $ziel 'data'
        if (-not (Test-Path (Join-Path $daten 'settings.json'))) {
            $orte = @($(if ($kanal -ne 'main') { $env:LOCALAPPDATA }), [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('MyDocuments'), (Join-Path $env:USERPROFILE 'Downloads')) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -Unique
            $alt = $orte | ForEach-Object { Get-ChildItem $_ -Directory -Recurse -Depth $(if ($_ -eq $env:LOCALAPPDATA) { 0 } else { 3 }) -Filter 'RobRun-Overlay*' -ErrorAction SilentlyContinue } |
                Where-Object { $_.FullName -ne $ziel -and (Test-Path (Join-Path $_.FullName 'src\app.py')) -and (Test-Path (Join-Path $_.FullName 'data\settings.json')) } |
                Sort-Object { (Get-Item (Join-Path $_.FullName 'data\settings.json')).LastWriteTime }, { (Get-Item (Join-Path $_.FullName 'data')).LastWriteTime } -Descending | Select-Object -First 1
            if ($alt) {
                Schritt "Uebernehme Lager und Einstellungen aus $($alt.FullName)"
                Beenden $alt.FullName
                Get-ChildItem (Join-Path $alt.FullName 'data') | Where-Object { $_.Name -notin 'diagnose', 'unbekannt', 'scan.log', 'fehler.log', 'letztes_bild.jpg', 'startfehler.txt' } | Copy-Item -Destination $daten -Recurse -Force
            }
        }

        $stand = Join-Path $ziel 'python\laufzeit.txt'
        if (-not ((Test-Path $py) -and (Test-Path $stand) -and ((Get-Content $stand -Raw).Trim() -eq $laufzeit))) {
            Schritt 'Lade Python (21 MB) ...'
            $tgz = Join-Path $tmp 'python.tar.gz'
            Laden $pyUrl $tgz
            if ((Get-FileHash $tgz -Algorithm SHA256).Hash -ne $pySha) { throw 'Python wurde nicht vollstaendig geladen. Bitte noch einmal versuchen.' }
            $alterPy = Join-Path $ziel 'python'
            if (Test-Path $alterPy) { Remove-Item $alterPy -Recurse -Force }
            & "$env:SystemRoot\System32\tar.exe" -xzf $tgz -C $ziel
            if ($LASTEXITCODE -ne 0 -or -not (Test-Path $py)) { throw 'Python konnte nicht entpackt werden.' }
            Schritt 'Lade Bausteine fuer Bilderkennung und Anzeige (ca. 130 MB, dauert etwas) ...'
            $anf = Join-Path $tmp 'anforderungen.txt'
            Laden "$basis/anforderungen.txt" $anf
            & $py -E -s -m pip install --disable-pip-version-check --no-warn-script-location --no-deps --only-binary ':all:' --require-hashes -q -r $anf
            if ($LASTEXITCODE -ne 0) { throw 'Die Bausteine konnten nicht geladen werden.' }
            & $py -E -s -c 'import numpy, cv2, PySide6.QtWidgets, PIL, mss'
            if ($LASTEXITCODE -ne 0) { throw 'Python startet auf diesem PC nicht richtig (Meldung steht oben).' }
            Set-Content $stand $laufzeit -Encoding ASCII
        }

        Schritt 'Lade das Overlay ...'
        $up = Join-Path $tmp 'updater.py'
        Laden "$basis/src/updater.py" $up
        & $py -E -s $up --installieren $ziel
        if ($LASTEXITCODE -ne 0) { throw 'Das Overlay konnte nicht geladen werden.' }

        Schritt 'Lade Item-Bilder von MetaForge (beim ersten Mal 1-2 Minuten) ...'
        & $py -E -s (Join-Path $ziel 'download_icons.py') | Out-Null

        Schritt 'Lege Verknuepfungen an ...'
        $ws = New-Object -ComObject WScript.Shell
        foreach ($o in [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) {
            if (-not $o) { continue }
            $v = $ws.CreateShortcut((Join-Path $o "$name.lnk"))
            $v.TargetPath = Join-Path $ziel 'python\pythonw.exe'
            $v.Arguments = '-E -s "' + (Join-Path $ziel 'starter.py') + '"'
            $v.WorkingDirectory = $ziel
            $v.IconLocation = Join-Path $ziel 'assets\robrun.ico'
            $v.Description = 'Inventar-Overlay fuer ROB RUN'
            $v.Save()
        }
        if (-not $env:ROBRUN_NICHT_STARTEN) { Start-Process (Join-Path $ziel 'python\pythonw.exe') -ArgumentList ('-E -s "' + (Join-Path $ziel 'starter.py') + '"') -WorkingDirectory $ziel }

        Write-Host ''
        Write-Host 'Fertig!' -ForegroundColor Green
        Write-Host ' - Das Overlay laeuft. Symbol: unten rechts neben der Uhr.'
        Write-Host ' - Im Spiel "Randloses Fenster" einstellen und das Inventar mit TAB oeffnen.'
        Write-Host (' - Naechstes Mal: "' + $name + '" auf dem Desktop doppelklicken. Updates kommen von selbst.')
        if ($alt -and $kanal -eq 'main') { Write-Host " - Der alte Ordner wird nicht mehr gebraucht: $($alt.FullName)" }
    } catch {
        Write-Host ''
        Write-Host "Das hat nicht geklappt: $($_.Exception.Message)" -ForegroundColor Red
        Write-Host 'Bitte ein Foto von diesem Fenster machen und weiterschicken.'
        if ($env:ROBRUN_NICHT_STARTEN) { throw }
    } finally {
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}
