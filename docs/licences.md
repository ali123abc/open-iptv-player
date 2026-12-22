# Licences of what we ship

Checked 2026-12-22 from package metadata and the upstream projects' published pages.
This is an engineering note, not legal advice.

| Part | Licence | Status |
| --- | --- | --- |
| This project | MIT ([LICENSE](../LICENSE)) | OK |
| `flet`, `flet-video` (Python and Flutter side) | Apache-2.0 | Needs notice text in installers (below) |
| `media_kit`, `media_kit_video` (Dart) | MIT | Needs notice text in installers |
| libmpv + FFmpeg, macOS build (`media_kit_libs_macos_video`) | LGPL-2.1: upstream says mpv is built with `-Dgpl=false` and FFmpeg without `--enable-gpl` or `--enable-nonfree` | OK if we meet the LGPL terms |
| libmpv + FFmpeg, Windows build (`media_kit_libs_windows_video`) | mpv is built LGPL: the DLL's embedded build options contain `-Dgpl=false`. FFmpeg's own `--enable-gpl` flag cannot be read from the binary, but it has no x264/x265 encoder or other GPL-only libraries listed | Mostly confirmed, see below |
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

## Windows check (2026-12-22)

Checked the archive that `media_kit_libs_windows_video` downloads
(`mpv-dev-x86_64-20241021-git-0f78584.7z`, MD5 `6ecf18e85b093c3f7edb16f3ee6603f3`, the
hash pinned upstream). It was inspected as data and never run.

- `libmpv-2.dll` records its mpv build options: `-Dgpl=false`. That makes mpv LGPL-2.1+.
- Its feature list (libass, libplacebo, libbluray, libarchive, lcms2, zimg, uchardet,
  shaderc, spirv-cross, FFmpeg) has no GPL-only library such as x264 or x265.
- The FFmpeg libraries are linked inside that one DLL, so it is a separate file users can
  replace, which the LGPL needs. The DLL does not print FFmpeg's `--enable-gpl` setting,
  so that one point rests on the missing GPL libraries and on upstream's description of
  these builds, not on a direct reading.
- This is the archive the current upstream source pins, not the exact bytes from a
  specific CI run, because the CI artifact host is blocked from this environment. Repeat
  on the real installer if you want certainty: `libmpv-2.dll` sits next to the .exe.

## What is covered and what is missing

- Done: `THIRD_PARTY_NOTICES.md` and the LGPL-2.1 text (`licenses/`) are put in a
  `Licences` folder by `packaging/package.sh`. It is in the Windows installer (next to the
  app), the macOS disk image (beside the app) and both zips. The packaging scripts fail
  the build if the folder is missing.
- No in-app "About / Licences" view. It fits the settings screen in PR 105 and is left
  until that merges.
- The Windows libmpv could not be checked against a specific release's exact bytes, and
  FFmpeg's `--enable-gpl` flag is not readable from the DLL (see above).
- Repeat the check after each flet-video upgrade, since it can change the libmpv build.
