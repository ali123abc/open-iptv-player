# Installing Open IPTV Player

Download the newest release from
[GitHub Releases](https://github.com/ali123abc/open-iptv-player/releases/latest).
The app checks for newer releases once a day and links you to them (ADR 0014).

The builds are not signed yet (issue #73), so the first launch needs one extra step.

## macOS (experimental)

Windows is the supported version of 1.0. The Mac app is experimental: on an older Intel
MacBook the video flashes and lags badly (issue #118), and the Mac download can be missing
from a release when GitHub's Mac build machines are busy. Mac work is paused until it can
be tested on a newer Apple silicon Mac.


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

## Your account

Sign in with your provider's server address, username and password. They are stored in
the system keychain (macOS Keychain or Windows Credential Manager), never in a file.
