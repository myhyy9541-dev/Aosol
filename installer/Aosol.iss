#define MyAppName "Aosol"
#define MyAppVersion "1.4.0"
#define MyAppPublisher "Aosol"
#define MyAppExeName "Aosol.exe"

[Setup]
AppId={{9E55ED49-2C0B-4E57-A3E2-83A508741E46}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://github.com/myhyy9541-dev/Aosol
DefaultDirName={localappdata}\Programs\Aosol
DefaultGroupName=Aosol
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
SetupIconFile=..\assets\aosol.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
OutputDir=..\dist-installer
OutputBaseFilename=Aosol-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "إنشاء اختصار على سطح المكتب"; GroupDescription: "اختصارات البرنامج:"; Flags: unchecked

[Files]
Source: "..\dist\Aosol.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Aosol"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\Aosol"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "تشغيل Aosol"; Flags: nowait postinstall skipifsilent
