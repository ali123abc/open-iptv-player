; Inno Setup script for the Windows installer (issue #72). Built by installer.sh in CI.
; Per-user install: no admin rights, Start menu entry, uninstaller in Settings > Apps.
; AppVersion, SourceDir and OutputDir come from the command line (/D...).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F1C2B9E-3D4A-4E5F-9A7B-0C1D2E3F4A5B}
AppName=Open IPTV Player
AppVersion={#AppVersion}
AppVerName=Open IPTV Player {#AppVersion}
AppPublisher=open-iptv-player contributors
AppPublisherURL=https://github.com/ali123abc/open-iptv-player
AppSupportURL=https://github.com/ali123abc/open-iptv-player/issues
AppUpdatesURL=https://github.com/ali123abc/open-iptv-player/releases
DefaultDirName={localappdata}\Programs\Open IPTV Player
DefaultGroupName=Open IPTV Player
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename=Open-IPTV-Player-{#AppVersion}-windows-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\open-iptv-player.exe
CloseApplications=yes

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Open IPTV Player"; Filename: "{app}\open-iptv-player.exe"
Name: "{userdesktop}\Open IPTV Player"; Filename: "{app}\open-iptv-player.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Run]
Filename: "{app}\open-iptv-player.exe"; Description: "Start Open IPTV Player"; Flags: nowait postinstall skipifsilent
