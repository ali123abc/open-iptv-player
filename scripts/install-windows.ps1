<#
Installs or updates Open IPTV Player on Windows.

  powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
  powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1 -File "$HOME\Downloads\x.zip"

(-ExecutionPolicy Bypass applies to this one run only; nothing is changed on the computer.)

With no -File it takes the newest release's setup. With -File it uses a setup .exe or zip you
already downloaded; that is how to install a test build from GitHub Actions, which needs a
GitHub sign-in to download (the zip holds the setup inside).

Steps, each said before it happens: get the file and check it; run the setup silently (it
installs for your user only and keeps the old data); clear the "downloaded from the internet"
mark on that one file; move older downloaded setups and zips to the Recycle Bin; start the app.

It never changes SmartScreen, Defender or the execution policy for the computer. Your saved
login (Credential Manager), settings and downloaded films live outside the app and are not
touched.

For tests: IPTV_RELEASES_URL, IPTV_INSTALL_DIR, IPTV_DOWNLOADS_DIR, IPTV_TRASH_DIR,
IPTV_NO_OPEN=1 and IPTV_SKIP_SETUP=1 replace the real places and steps.
#>
param([string]$File)

$ErrorActionPreference = 'Stop'
$Repo = 'ali123abc/open-iptv-player'
$Exe = 'open-iptv-player.exe'
$override = [bool]$env:IPTV_RELEASES_URL
$ReleasesUrl = if ($override) { $env:IPTV_RELEASES_URL } else { "https://api.github.com/repos/$Repo/releases?per_page=30" }
$Downloads = if ($env:IPTV_DOWNLOADS_DIR) { $env:IPTV_DOWNLOADS_DIR } else { Join-Path $env:USERPROFILE 'Downloads' }
$InstallDir = if ($env:IPTV_INSTALL_DIR) { $env:IPTV_INSTALL_DIR } else { Join-Path $env:LOCALAPPDATA 'Programs\Open IPTV Player' }

function Say([string]$text) { Write-Host $text }
function Fail([string]$text) { [Console]::Error.WriteLine("Error: $text"); exit 1 }

function Send-ToRecycleBin([string]$path) {
    if ($env:IPTV_TRASH_DIR) {  # tests: a folder stands in for the Recycle Bin
        New-Item -ItemType Directory -Force -Path $env:IPTV_TRASH_DIR | Out-Null
        $dest = Join-Path $env:IPTV_TRASH_DIR ((Split-Path $path -Leaf) + '.' + [guid]::NewGuid().ToString('N').Substring(0, 8))
        Move-Item -LiteralPath $path -Destination $dest
    } else {
        Add-Type -AssemblyName Microsoft.VisualBasic
        if (Test-Path -LiteralPath $path -PathType Container) {
            [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($path, 'OnlyErrorDialogs', 'SendToRecycleBin')
        } else {
            [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($path, 'OnlyErrorDialogs', 'SendToRecycleBin')
        }
    }
    Say "  moved to the Recycle Bin: $path"
}

function Clear-Mark([string]$path) {  # the "downloaded from the internet" mark, on this file only
    if (Get-Command Unblock-File -ErrorAction SilentlyContinue) {
        try { Unblock-File -LiteralPath $path } catch { }  # best effort
    }
}

function Test-Zip([string]$path) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    try {
        $z = [System.IO.Compression.ZipFile]::OpenRead($path)
        $z.Dispose()
        return $true
    } catch { return $false }
}

function Expand-Zip([string]$path, [string]$to) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($path, $to)
}

function Test-Program([string]$path) {
    $stream = [System.IO.File]::OpenRead($path)
    try {
        $first = New-Object byte[] 2
        $read = $stream.Read($first, 0, 2)
        return ($read -eq 2 -and $first[0] -eq 0x4D -and $first[1] -eq 0x5A)  # "MZ"
    } finally { $stream.Dispose() }
}

$work = Join-Path ([System.IO.Path]::GetTempPath()) ('iptv-install-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work | Out-Null
try {
    if ($File) {
        if (-not (Test-Path -LiteralPath $File -PathType Leaf)) { Fail "no such file: $File" }
        $source = (Resolve-Path -LiteralPath $File).Path
        Say "Using the file you gave: $source"
    } else {
        Say 'Looking for the newest release...'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $releases = Invoke-RestMethod -Uri $ReleasesUrl -Headers @{ Accept = 'application/vnd.github+json' }
        $asset = $null
        $tag = $null
        foreach ($release in $releases) {
            if ($release.prerelease -or $release.draft) { continue }
            $found = @($release.assets | Where-Object { $_.name -like '*-windows-setup.exe' }) | Select-Object -First 1
            if (-not $found) { $found = @($release.assets | Where-Object { $_.name -like '*windows.zip' }) | Select-Object -First 1 }
            if ($found) { $asset = $found; $tag = $release.tag_name; break }
        }
        if (-not $asset) { Fail 'no release has a Windows file attached. Nothing was changed.' }
        $url = $asset.browser_download_url
        if (-not $override -and -not $url.StartsWith("https://github.com/$Repo/releases/download/")) {
            Fail 'the release lists a download address that is not from this project: stopping'
        }
        Say "Newest release: $tag ($($asset.name))"
        Say 'Downloading it...'
        $source = Join-Path $work (Split-Path $asset.name -Leaf)
        Invoke-WebRequest -Uri $url -OutFile $source -UseBasicParsing
    }

    Say 'Checking the file...'
    $item = Get-Item -LiteralPath $source
    if ($item.Length -eq 0) { Fail 'the file is empty' }
    $setup = $null
    $portable = $null
    if ($item.Extension -ieq '.exe') {
        if (-not (Test-Program $source)) { Fail 'this is not a Windows program' }
        $setup = $source
    } else {
        if (-not (Test-Zip $source)) { Fail 'this file is not a zip or a setup program' }
        $out = Join-Path $work 'outer'
        Expand-Zip $source $out
        $setup = Get-ChildItem -LiteralPath $out -Recurse -Filter '*-windows-setup.exe' | Select-Object -First 1 -ExpandProperty FullName
        if (-not $setup) {
            $inner = Get-ChildItem -LiteralPath $out -Recurse -Filter '*windows*.zip' | Select-Object -First 1 -ExpandProperty FullName
            $root = $out
            if ($inner) { $root = Join-Path $work 'inner'; Expand-Zip $inner $root }
            if (Test-Path -LiteralPath (Join-Path $root $Exe)) { $portable = $root }
            else { Fail 'this file has no Windows app inside (is it the Mac build?)' }
        }
    }

    if ($setup) {
        Say 'Clearing the downloaded-from-the-internet mark on this setup only...'
        Clear-Mark $setup
        Say 'Running the setup (for your user only, no administrator needed)...'
        if (-not $env:IPTV_SKIP_SETUP) {
            $run = Start-Process -FilePath $setup -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
            if ($run.ExitCode -ne 0) { Fail "the setup stopped with code $($run.ExitCode); your previous version is still in place" }
        }
    } else {
        Say "Installing the unzipped app to $InstallDir ..."
        $previous = "$InstallDir.previous"
        if (Test-Path -LiteralPath $previous) { Send-ToRecycleBin $previous }
        if (Test-Path -LiteralPath $InstallDir) { Move-Item -LiteralPath $InstallDir -Destination $previous }
        try {
            New-Item -ItemType Directory -Force -Path (Split-Path $InstallDir) | Out-Null
            Copy-Item -LiteralPath $portable -Destination $InstallDir -Recurse
            foreach ($f in (Get-ChildItem -LiteralPath $InstallDir -Recurse -File)) { Clear-Mark $f.FullName }
        } catch {
            if (Test-Path -LiteralPath $InstallDir) { Remove-Item -LiteralPath $InstallDir -Recurse -Force }
            if (Test-Path -LiteralPath $previous) { Move-Item -LiteralPath $previous -Destination $InstallDir }
            Fail 'could not copy the app; your previous copy is back in place'
        }
        if (Test-Path -LiteralPath $previous) { Send-ToRecycleBin $previous }
    }

    $installed = Join-Path $InstallDir $Exe
    if (-not $env:IPTV_SKIP_SETUP -and -not (Test-Path -LiteralPath $installed)) {
        Fail "the app was not found at $installed after installing"
    }

    Say 'Tidying up older downloaded builds...'
    $moved = 0
    if (Test-Path -LiteralPath $Downloads) {
        foreach ($pattern in @('Open-IPTV-Player-*-windows-setup.exe', 'open-iptv-player-windows*.zip')) {
            foreach ($old in (Get-ChildItem -LiteralPath $Downloads -Filter $pattern -File)) {
                if ($old.FullName -eq $source) { continue }  # never the file you gave
                Send-ToRecycleBin $old.FullName
                $moved++
            }
        }
    }
    if ($moved -eq 0) { Say '  nothing to clean up' }

    Say "Installed: $installed"
    if (-not $env:IPTV_NO_OPEN -and (Test-Path -LiteralPath $installed)) {
        Say 'Opening it...'
        Start-Process -FilePath $installed
    }
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
