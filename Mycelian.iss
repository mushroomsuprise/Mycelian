#define MyAppName "Mycelian"
#define MyAppVersion "1.14.8"
#define MyAppPublisher "mushroomsuprise"
#define MyAppExeName "Mycelian.exe"
#define MyAppAssocName MyAppName + " File"
#define MyAppAssocExt ".myp"
#define MyAppAssocKey StringChange(MyAppAssocName, " ", "") + MyAppAssocExt

; Templates - Comment/uncomment lines to control which templates get included

[Setup]
; NOTE: The value of AppId uniquely identifies this application. Do not use the same AppId value in installers for other applications.
; (To generate a new GUID, click Tools | Generate GUID inside the IDE.)
AppId={{FC47E117-F1A9-4869-A0D3-A3D70F23A243}}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName=C:\{#MyAppName}
DisableDirPage=no
ChangesAssociations=yes
DisableProgramGroupPage=no
OutputDir=Installers
OutputBaseFilename=Mycelian v{#MyAppVersion}
Compression=lzma
SolidCompression=yes
WizardStyle=modern
SetupIconFile="assets\default_assets\icons\Mycelian.ico"
UsePreviousAppDir=yes
UsePreviousGroup=yes
UsePreviousTasks=no
UsePreviousLanguage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Main executable - always overwrite
Source: "Mycelian.exe"; DestDir: "{app}"; Flags: ignoreversion

; Folder layout (build.py --layout folder, the default): the Python runtime, DLLs and
; bundled packages Mycelian.exe loads from runtime\ next to it. A one-file build has no
; runtime\ folder (build.py removes a stale one), so this line is skipped there.
; [InstallDelete] below empties the old runtime\ first, so files a newer build no longer
; ships can't be picked up by mistake.
Source: "runtime\*"; DestDir: "{app}\runtime"; Flags: ignoreversion recursesubdirs createallsubdirs skipifsourcedoesntexist

; Pause alerts exe - always overwrite
; Source: "pause_alerts.exe"; DestDir: "{app}"; Flags: ignoreversion

; README file
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

; Streamdeck plugin, always overwrite
Source: "sd_plugin\*"; DestDir: "{app}\sd_plugin"; Flags: ignoreversion recursesubdirs createallsubdirs

; Factorio companion mod (copied into the user's Factorio mods folder by Mycelian)
Source: "factorio_mod\*"; DestDir: "{app}\factorio_mod"; Flags: ignoreversion recursesubdirs createallsubdirs

; Logs directory - only if doesn't exist
;Source: "logs\"; DestDir: "{app}\logs"; Flags: ignoreversion recursesubdirs createallsubdirs onlyifdoesntexist

; Templates - force overwrite of HTML templates
; HTML templates (comment/uncomment to include/exclude)
Source: "templates\activity_feed.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\bitbar.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\bitboss.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\chat.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\counter.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\pausedalerts.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\roulette.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\source_controls.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\subbar.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\title.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\alerts.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\giveaway.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\ff7.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\factorio.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\bitcounter.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\poll.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\predictions.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\steam_achievements.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\starting_soon.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\be_right_back.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\stream_ending.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\stream_health.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\queue_dock.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\ads_dock.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\archipelago.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\hype_cup.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\subcounter.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\splits.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\spotify.html"; DestDir: "{app}\templates"; Flags: ignoreversion
Source: "templates\trophies.html"; DestDir: "{app}\templates"; Flags: ignoreversion

; JSON config files are staged to a temporary directory; a merge script will add only missing keys into existing configs
Source: "templates\template_configs\activity_feed.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\bitbar.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\bitboss.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\chat.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\counter.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\pausedalerts.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\roulette.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\source_controls.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\subbar.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\title.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\alerts.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\giveaway.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\ff7.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\factorio.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\bitcounter.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\poll.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\predictions.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\steam_achievements.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\starting_soon.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\be_right_back.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\stream_ending.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\stream_health.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\queue_dock.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\ads_dock.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\archipelago.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\hype_cup.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\subcounter.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\splits.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\spotify.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs
Source: "templates\template_configs\trophies.json"; DestDir: "{app}\templates\template_configs_temp"; Flags: recursesubdirs createallsubdirs

; Spore Studio
Source: "templates\_boilerplates\*"; DestDir: "{app}\templates\_boilerplates"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\bitcounter.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\giveaway.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\poll.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\predictions.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\steam_achievements.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\starting_soon.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\be_right_back.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\stream_ending.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\archipelago.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\hype_cup.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\subcounter.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "templates\_spore\splits.spore.json"; DestDir: "{app}\templates\_spore"; Flags: ignoreversion recursesubdirs createallsubdirs

; Themes
Source: "themes\*"; DestDir: "{app}\themes"; Flags: onlyifdoesntexist recursesubdirs createallsubdirs

; Python merge script - compiled executable
Source: "merge_template_configs.exe"; DestDir: "{app}"; Flags: ignoreversion

; Assets - what the built-in overlays use; media the user can replace only if it doesn't exist
Source: "assets\default_assets\*"; DestDir: "{app}\assets\default_assets"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "assets\ff7\*"; DestDir: "{app}\assets\ff7"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "assets\pausedalerts\*"; DestDir: "{app}\assets\pausedalerts"; Flags: onlyifdoesntexist recursesubdirs createallsubdirs
Source: "assets\bitboss\*"; DestDir: "{app}\assets\bitboss"; Flags: onlyifdoesntexist recursesubdirs createallsubdirs
Source: "assets\bitcounter\*"; DestDir: "{app}\assets\bitcounter"; Flags: onlyifdoesntexist recursesubdirs createallsubdirs
Source: "assets\trophies\*"; DestDir: "{app}\assets\trophies"; Flags: onlyifdoesntexist recursesubdirs createallsubdirs
Source: "assets\roulette\*"; DestDir: "{app}\assets\roulette"; Flags: onlyifdoesntexist recursesubdirs createallsubdirs

[InstallDelete]
; Replace the runtime folder as a whole (it only holds build output, never user data).
; Also clears it when a one-file build is installed over a folder-layout install.
Type: filesandordirs; Name: "{app}\runtime"

[UninstallDelete]
; The in-app updater can add runtime files the installer never recorded.
Type: filesandordirs; Name: "{app}\runtime"

[Registry]
Root: HKA; Subkey: "Software\Classes\{#MyAppAssocExt}\OpenWithProgids"; ValueType: string; ValueName: "{#MyAppAssocKey}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\{#MyAppAssocKey}"; ValueType: string; ValueName: ""; ValueData: "{#MyAppAssocName}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\{#MyAppAssocKey}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"
Root: HKA; Subkey: "Software\Classes\{#MyAppAssocKey}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".myp"; ValueData: ""

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
; Merge new template config keys into existing configs (creates missing files) before launching the app
Filename: "{app}\merge_template_configs.exe"; Parameters: "--temp-dir ""{app}\templates\template_configs_temp"" --final-dir ""{app}\templates\template_configs"""; StatusMsg: "Merging template configuration files..."; Flags: waituntilterminated

; Launch with PyInstaller 6.x environment reset to prevent DLL loading errors
; PYINSTALLER_RESET_ENVIRONMENT=1 forces PyInstaller to create a fresh temp directory
; instead of trying to reuse the deleted one from the previous process.
Filename: "cmd.exe"; Parameters: "/c ""set PYINSTALLER_RESET_ENVIRONMENT=1 && timeout /t 2 /nobreak >nul && cd /d ""{app}"" && start """" ""{app}\{#MyAppExeName}"" --launched-from-installer"""; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent runasoriginaluser; WorkingDir: "{app}"