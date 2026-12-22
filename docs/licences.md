# Licences of what we ship

Checked 2026-12-22 from package metadata and the upstream projects' published pages.
This is an engineering note, not legal advice.

| Part | Licence | Status |
| --- | --- | --- |
| This project | MIT ([LICENSE](../LICENSE)) | OK |
| `flet`, `flet-video` (Python and Flutter side) | Apache-2.0 | Needs notice text in installers (below) |
| `media_kit`, `media_kit_video` (Dart) | MIT | Needs notice text in installers |
| libmpv + FFmpeg, macOS build (`media_kit_libs_macos_video`) | LGPL-2.1: upstream says mpv is built with `-Dgpl=false` and FFmpeg without `--enable-gpl` or `--enable-nonfree` | OK if we meet the LGPL terms |
| libmpv + FFmpeg, Windows build (`media_kit_libs_windows_video`) | **Not confirmed.** Upstream's page does not state the licence or build flags | Needs a human check |
| Python dependencies (httpx, pydantic, keyring, platformdirs, defusedxml) | BSD / MIT / PSF-style | Needs notice text in installers |

## What the LGPL asks of us

libmpv and FFmpeg are loaded as separate shared libraries, which is the arrangement the
LGPL is designed for. To comply we should:

1. Say in the app and docs that it uses libmpv and FFmpeg under the LGPL, and link to
   their source and licence text.
2. Include the LGPL text and the third-party notices in the macOS and Windows installers.
3. Not stop users replacing the libraries with their own build. The bundles must keep them
   as separate files, not statically linked into our executable.
4. Make sure the bundled libraries really are the LGPL builds. A GPL build (with x264
   and similar) would require the whole app to be offered under GPL.

## What is missing today

- No third-party notices file, and no licence texts, in the installers (items 1 and 2).
- No in-app "About / Licences" view. It fits the settings screen in PR 105 and is left
  until that merges.
- Nobody has opened the built Windows app to confirm which libmpv build it contains
  (item 4). To check: install the Windows build, find `libmpv-2.dll` and the FFmpeg DLLs
  and look at their version text, or ask the `media-kit` maintainers. If it is GPL,
  switch to an LGPL build before 1.0.
- The same check should be repeated after each flet-video upgrade, since it can change
  the libmpv build.
