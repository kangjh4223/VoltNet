; VoltNet 설치 파일 (Inno Setup 6). build.ps1 이 부른다: ISCC /DAppVersion=1.0.0 voltnet.iss → dist\VoltNet-Setup-<버전>.exe
;
; 하는 일: build\dist\VoltNet\ (PyInstaller 결과)을 Program Files 에 복사하고 시작 메뉴 바로 가기를 만든다.
; 하지 않는 일: 실험 기능의 관리자 도우미(작업 스케줄러) 등록. 허용할 외장 어댑터가 PC 마다 달라서 앱의 설정('권한 창 없이 사용')에서 한다 (UAC 1번).
; 제거할 때: 그 도우미를 지운다 (VoltNet.exe --uninstall-cleanup). 기록(%LOCALAPPDATA%\netdiag)은 남긴다.

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{560F2160-C546-4FB3-A452-066425A2D995}
AppName=VoltNet
AppVersion={#AppVersion}
AppPublisher=VoltNet
AppPublisherURL=https://github.com/kangjh4223/VoltNet
DefaultDirName={autopf}\VoltNet
DefaultGroupName=VoltNet
DisableProgramGroupPage=yes
; 기본은 관리자 설치 (제거할 때 도우미를 지우려면 관리자 권한이 필요). 관리자 권한 없이 내 계정에만 설치: /CURRENTUSER
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=VoltNet-Setup-{#AppVersion}
SetupIconFile=..\build\VoltNet.ico
UninstallDisplayIcon={app}\VoltNet.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
#if FileExists(AddBackslash(CompilerPath) + "Languages\Korean.isl")
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
#endif
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\build\dist\VoltNet\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\VoltNet"; Filename: "{app}\VoltNet.exe"
Name: "{autodesktop}\VoltNet"; Filename: "{app}\VoltNet.exe"; Tasks: desktopicon

[Run]
; 설치를 관리자로 했어도 앱은 원래 사용자 권한으로 띄운다 (postinstall 의 기본 동작)
Filename: "{app}\VoltNet.exe"; Description: "{cm:LaunchProgram,VoltNet}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\VoltNet.exe"; Parameters: "--uninstall-cleanup"; Flags: runhidden; RunOnceId: "RemoveAdminHelper"; Check: IsAdminInstallMode
