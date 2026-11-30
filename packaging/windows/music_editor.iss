; Inno Setup script for the Windows installer.
; Built by scripts/build.py, which passes /DAppVersion=... /DSourceDir=... /DOutputDir=...

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\..\dist\MusicEditor"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\dist"
#endif
#ifndef IconFile
  #define IconFile "..\build\icon.ico"
#endif

[Setup]
AppId={{8E4C2F6B-3A1D-4C59-9B7E-6D2A1F0C5E31}
AppName=Music Editor
AppVersion={#AppVersion}
AppPublisher=Music Editor
AppPublisherURL=https://github.com/Zomby010/Music_editor
DefaultDirName={autopf}\Music Editor
DefaultGroupName=Music Editor
DisableProgramGroupPage=yes
OutputDir={#OutputDir}
OutputBaseFilename=MusicEditor-{#AppVersion}-windows-setup
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\MusicEditor.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequiredOverridesAllowed=dialog
ChangesAssociations=yes

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "assoc"; Description: "Open Music Editor projects (.mep) with Music Editor"; GroupDescription: "File types:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Music Editor"; Filename: "{app}\MusicEditor.exe"
Name: "{group}\Uninstall Music Editor"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Music Editor"; Filename: "{app}\MusicEditor.exe"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.mep"; ValueType: string; ValueName: ""; ValueData: "MusicEditor.Project"; Flags: uninsdeletevalue; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\MusicEditor.Project"; ValueType: string; ValueName: ""; ValueData: "Music Editor project"; Flags: uninsdeletekey; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\MusicEditor.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\MusicEditor.exe,0"; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\MusicEditor.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\MusicEditor.exe"" ""%1"""; Tasks: assoc

[Run]
Filename: "{app}\MusicEditor.exe"; Description: "{cm:LaunchProgram,Music Editor}"; Flags: nowait postinstall skipifsilent

[Code]
// Settings, the sound library, presets, the AI Pack and caches live in the user's data folders.
// They are kept on uninstall unless the user asks to remove them. Downloads, projects and kits
// (the user's own work) are never deleted.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\MusicEditor');
    if DirExists(DataDir) or DirExists(ExpandConstant('{userappdata}\MusicEditor')) then
      if MsgBox('Also delete Music Editor settings, sound library index, presets, AI Pack, models and caches?' + #13#10 +
                'Your downloads, projects, kits and exported files are kept.',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(ExpandConstant('{userappdata}\MusicEditor'), True, True, True);
        DelTree(DataDir + '\ai_pack', True, True, True);
        DelTree(DataDir + '\models', True, True, True);
        DelTree(DataDir + '\stems_cache', True, True, True);
        DelTree(DataDir + '\autosave', True, True, True);
        DelTree(DataDir + '\logs', True, True, True);
        DelTree(DataDir + '\presets', True, True, True);
        DelTree(DataDir + '\export_presets', True, True, True);
        DeleteFile(DataDir + '\library.sqlite');
        DeleteFile(DataDir + '\download_history.json');
        RemoveDir(DataDir);
      end;
  end;
end;
