[Setup]
AppId=SpaceCam.Local.Desktop
AppName=SpaceCam
AppPublisher=wanci
AppVersion=7.0
VersionInfoVersion=7.0.0.0
AppVerName=SpaceCam 7.0
DefaultDirName={localappdata}\Programs\SpaceCam
DefaultGroupName=SpaceCam
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
MinVersion=10.0
WizardStyle=modern
SetupIconFile=..\assets\SpaceCam.ico
UninstallDisplayIcon={app}\SpaceCam.exe
OutputDir=..\artifacts
OutputBaseFilename=SpaceCam-7.0-Setup
Compression=zip/3
SolidCompression=no
CloseApplications=no
CreateUninstallRegKey=not TestInstall
[Languages]
Name: "zh"; MessagesFile: "..\.tools\v5\chinese.isl"
[Files]
Source: "..\.tools\v7\bundle\*"; DestDir: "{app}"; Excludes: "*.pyc,__pycache__,projects"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\SpaceCam"; Filename: "{app}\SpaceCam.exe"; Check: not TestInstall
Name: "{group}\安装 CUDA 训练组件"; Filename: "{app}\scripts\enable-cuda.cmd"; WorkingDir: "{app}"; Check: not TestInstall
Name: "{group}\使用说明"; Filename: "{app}\SpaceCam使用说明.txt"; Check: not TestInstall
Name: "{userdesktop}\SpaceCam"; Filename: "{app}\SpaceCam.exe"; Check: not TestInstall
[Run]
Filename: "{app}\scripts\enable-cuda.cmd"; Description: "联网安装可选的 NVIDIA CUDA 训练组件（数 GB）"; Flags: postinstall unchecked skipifsilent shellexec
Filename: "{app}\SpaceCam.exe"; Description: "启动 SpaceCam"; Flags: postinstall skipifsilent nowait
[UninstallDelete]
Type: files; Name: "{app}\config\install-id.txt"
Type: files; Name: "{app}\config\storage.txt"
[Code]
var
  Storage: TInputDirWizardPage;
function TestInstall: Boolean;
begin
  Result := ExpandConstant('{param:TESTMODE|0}') = '1';
end;
procedure InitializeWizard;
begin
  Storage := CreateInputDirPage(wpSelectDir,'选择作品目录','素材、训练记录和模型保存在这里',
    '请使用空间充足的本地磁盘，建议预留至少 20 GB。卸载后保留作品。',False,'');
  Storage.Add('作品目录');
  Storage.Values[0] := ExpandConstant('{param:PROJECTS|{localappdata}\SpaceCam\Projects}');
end;
procedure CurStepChanged(CurStep: TSetupStep);
var
  Config: String;
  Lines: TArrayOfString;

begin
  if CurStep = ssPostInstall then begin
    Config := ExpandConstant('{app}\config\');
    if not ForceDirectories(Storage.Values[0]) then RaiseException('创建作品目录失败');
    SetArrayLength(Lines,1);
    Lines[0] := Storage.Values[0];
    if not SaveStringsToUTF8File(Config+'storage.txt', Lines, False) then RaiseException('保存作品目录失败');
    if not SaveStringToFile(Config+'install-id.txt', GetSHA256OfString(AnsiString(ExpandConstant('{app}'))), False) then RaiseException('保存安装标识失败');
  end;
end;
procedure CurPageChanged(CurPageID: Integer);
var Text: TArrayOfString;
begin
  if (CurPageID = Storage.ID) and LoadStringsFromFile(ExpandConstant('{app}\config\storage.txt'),Text) then
    if GetArrayLength(Text) > 0 then Storage.Values[0] := Text[0];
end;
