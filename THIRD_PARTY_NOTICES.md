# Third-party notices

Open IPTV Player is MIT-licensed ([LICENSE](LICENSE)). It includes or uses the software
below. Each keeps its own licence and copyright. This file ships inside the installers
and zips, next to the full LGPL text in [licenses/LGPL-2.1.txt](licenses/LGPL-2.1.txt).

## Video engine: libmpv and FFmpeg (LGPL)

Playback uses **libmpv** (from [mpv](https://mpv.io)), which bundles **FFmpeg**
libraries, and companions such as libass, libplacebo and libbluray. They come from the
`media_kit` project's prebuilt libraries, loaded by `flet-video`, and are used under the
**GNU Lesser General Public License, version 2.1 or later** (full text in
`licenses/LGPL-2.1.txt`). The Windows libmpv is built with `-Dgpl=false`; the macOS build
is documented upstream as LGPL.

- mpv source: <https://github.com/mpv-player/mpv>
- FFmpeg source: <https://ffmpeg.org/download.html>
- Build scripts for the Windows libraries:
  <https://github.com/media-kit/libmpv-win32-video-cmake>
- Build scripts for the macOS libraries: <https://github.com/media-kit/libmpv-darwin-build>

The libraries are shipped as separate files (`libmpv-2.dll` on Windows, the libmpv and
FFmpeg frameworks inside the app on macOS), not compiled into our own code. You may
replace them with your own build of the same libraries.

## Other components

| Component | Licence |
| --- | --- |
| [Flet](https://flet.dev) and `flet-video` | Apache-2.0 |
| [media_kit](https://github.com/media-kit/media-kit) (Dart) | MIT |
| [Flutter](https://flutter.dev) engine | BSD-3-Clause |
| [Python](https://www.python.org) runtime | PSF-2.0 |
| [httpx](https://www.python-httpx.org) | BSD-3-Clause |
| [pydantic](https://docs.pydantic.dev) | MIT |
| [keyring](https://github.com/jaraco/keyring) | MIT |
| [platformdirs](https://github.com/tox-dev/platformdirs) | MIT |
| [defusedxml](https://github.com/tiran/defusedxml) | PSF-2.0 |

The installers may also contain smaller libraries pulled in by these (for example
Flutter plugins and Python packages). Their licence files stay inside the
application folder where the upstream project includes them. See
[docs/licences.md](docs/licences.md) for how this list was checked.
