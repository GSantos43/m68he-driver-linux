#define AppName "M68 HE Control"
#define AppVersion "0.9.0"

[Setup]
; Keep AppId unchanged across versions so upgrades replace prior installs cleanly.
AppId=M68HEControl-372E10A3
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=M68 HE Control
VersionInfoVersion=0.9.0.0
VersionInfoProductName={#AppName}
VersionInfoDescription=Instalador do M68 HE Control
DefaultDirName={localappdata}\Programs\M68 HE Control
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
CloseApplications=yes
RestartApplications=no
OutputDir=..\dist
OutputBaseFilename=M68HE-Control-Setup
SetupIconFile=m68he-control.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\M68HE-Control.exe

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\dist\M68HE-Control\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}\{#AppName}"; Filename: "{app}\M68HE-Control.exe"; IconFilename: "{app}\M68HE-Control.exe"; Comment: "Configurar e diagnosticar o teclado M68 HE"
Name: "{autoprograms}\{#AppName}\Desinstalar {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\M68HE-Control.exe"; IconFilename: "{app}\M68HE-Control.exe"; Comment: "Configurar e diagnosticar o teclado M68 HE"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; GroupDescription: "Atalhos adicionais:"

[Run]
Filename: "{app}\M68HE-Control.exe"; Description: "Abrir {#AppName}"; Flags: nowait postinstall skipifsilent
