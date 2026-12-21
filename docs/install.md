# Installing Open IPTV Player

Download the newest release from
[GitHub Releases](https://github.com/ali123abc/open-iptv-player/releases/latest).
The app checks for newer releases once a day and links you to them (ADR 0014).

The builds are not signed yet (issue #73), so the first launch needs one extra step.

## macOS

1. Download `Open-IPTV-Player-<version>-macos.dmg` and open it.
2. Drag **Open IPTV Player** onto the **Applications** shortcut.
3. The first time only: in Applications, Control-click the app and choose **Open**,
   then **Open** again. (On macOS 15 and later, if there is no Open button, go to
   **System Settings > Privacy & Security** and click **Open Anyway** next to the
   message about Open IPTV Player.)

To update, drag the new version over the old one. Your account stays in the Keychain
and your favourites and watch progress stay in your user folder.

To uninstall, drag the app to the Bin. Your saved data is in
`~/Library/Application Support/open-iptv-player`; delete that folder too if you want.

## Windows

The zip build works today: unzip it anywhere and run `open-iptv-player.exe`. A proper
installer is on its way (issue #72).

## Your account

Sign in with your provider's server address, username and password. They are stored in
the system keychain (macOS Keychain or Windows Credential Manager), never in a file.
