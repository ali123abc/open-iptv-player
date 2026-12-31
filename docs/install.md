# Installing Open IPTV Player

Download the newest release from
[GitHub Releases](https://github.com/ali123abc/open-iptv-player/releases/latest).
The app checks for newer releases once a day and links you to them (ADR 0014).

The builds are not signed yet (issue #73), so the first launch needs one extra step.

## macOS (occasional builds)

Mac builds are published now and then, not with every release, so the newest release may
not have one. Look for `Open-IPTV-Player-<version>-macos.dmg` among the release's files; the
latest Mac build is on the
[releases page](https://github.com/ali123abc/open-iptv-player/releases). It is built for
Apple silicon. An older Intel MacBook flashes and lags badly (issue #118).

1. Download `Open-IPTV-Player-<version>-macos.dmg` and open it.
2. Drag **Open IPTV Player** onto the **Applications** shortcut.
3. The first time only: in Applications, Control-click the app and choose **Open**,
   then **Open** again. (On macOS 15 and later, if there is no Open button, go to
   **System Settings > Privacy & Security** and click **Open Anyway** next to the
   message about Open IPTV Player.) If you are comfortable with Terminal, this does the
   same: `xattr -dr com.apple.quarantine "/Applications/Open IPTV Player.app"`.

To update, drag the new version over the old one. Your account stays in the Keychain
and your favourites and watch progress stay in your user folder.

To uninstall, drag the app to the Bin. Your saved data is in
`~/Library/Application Support/open-iptv-player`; delete that folder too if you want.

## Windows

1. Download `Open-IPTV-Player-<version>-windows-setup.exe` and run it. It installs for
   your user only, so it needs no administrator rights.
2. The first time only: if Windows shows "Windows protected your PC", click
   **More info**, then **Run anyway**. (The installer is not signed yet.)
3. Start the app from the Start menu.

To update, run the newer setup; it replaces the old version and keeps your data.

To uninstall, go to **Settings > Apps > Installed apps**, find Open IPTV Player and
choose **Uninstall**. Your saved data is in `%LOCALAPPDATA%\open-iptv-player`; delete that
folder too if you want.

If you prefer no installer, the zip on the same page works too: unzip it anywhere and
run `open-iptv-player.exe`.

### One command instead (Windows)

`scripts\install-windows.ps1` downloads the newest release's setup, runs it quietly for your
user, clears the "downloaded from the internet" mark on that one file, moves older downloaded
setups and zips to the Recycle Bin, and opens the app. It never changes SmartScreen, Defender
or the execution policy of the computer, and your login, settings and downloaded films stay
where they are.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1 -File "$HOME\Downloads\x.zip"
```

`-ExecutionPolicy Bypass` applies to that one run only. Use the second form for a test build
from GitHub Actions: it needs a GitHub sign-in, so download it in your browser first.

## Your account

Sign in with your provider's server address, username and password. They are stored in
the system keychain (macOS Keychain or Windows Credential Manager), never in a file.

## For maintainers: publishing a Mac build

Releases build Windows only, so they never wait on a Mac runner. To attach a Mac build to an
existing release: Actions > Build apps > Run workflow, choose `macos`, and set `release_tag`
(for example `open-iptv-player-v1.0.0`). The `.dmg` and `.zip` are added to that release.
