; Build on Windows:  iscc packaging\windows\scarlett-cli.iss
[Setup]
AppId=ScarlettCLI
AppName=Scarlett CLI
AppVersion=1.0.0
AppPublisher=MahanBiabani
DefaultDirName={localappdata}\Programs\scarlett-cli
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ChangesEnvironment=yes
OutputDir=output
OutputBaseFilename=scarlett-cli-setup

[Files]
Source: "scarlett-cli.cmd"; DestDir: "{app}"; Flags: ignoreversion
Source: "scarlett-cli.ps1"; DestDir: "{app}"; Flags: ignoreversion

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\scarlett-cli"

[Code]
var
  ProjectPage: TInputDirWizardPage;

function ConfigFile: String;
begin
  Result := ExpandConstant('{userappdata}\scarlett-cli\path.txt');
end;

function IsProject(Dir: String): Boolean;
begin
  Result := FileExists(AddBackslash(Dir) + 'backend\plugin_tools\cli.py');
end;

procedure InitializeWizard;
var
  Previous: String;
begin
  ProjectPage := CreateInputDirPage(wpWelcome, 'Scarlett project',
    'Where is Scarlett installed?',
    'Select the folder that contains the "backend" folder.', False, '');
  ProjectPage.Add('');
  { /PROJECT=... allows silent installs }
  Previous := ExpandConstant('{param:PROJECT|}');
  if Previous = '' then
    Previous := ExpandConstant('{%USERPROFILE}\Projects\Scarlett');
  ProjectPage.Values[0] := Previous;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = ProjectPage.ID) and not IsProject(ProjectPage.Values[0]) then
  begin
    MsgBox('This is not a Scarlett project with the plugin CLI. Update it with "git pull" or pick another folder.',
      mbError, MB_OK);
    Result := False;
  end;
end;

function UserPath: String;
begin
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', Result) then
    Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Path, App: String;
  Lines: TArrayOfString;
begin
  if CurStep <> ssPostInstall then
    exit;
  if IsProject(ProjectPage.Values[0]) then
  begin
    ForceDirectories(ExtractFileDir(ConfigFile));
    SetArrayLength(Lines, 1);
    Lines[0] := ProjectPage.Values[0];
    SaveStringsToUTF8File(ConfigFile, Lines, False);
  end;
  Path := UserPath;
  App := ExpandConstant('{app}');
  if Pos(';' + Lowercase(App) + ';', ';' + Lowercase(Path) + ';') = 0 then
  begin
    if (Path <> '') and (Path[Length(Path)] <> ';') then
      Path := Path + ';';
    RegWriteExpandStringValue(HKCU, 'Environment', 'Path', Path + App);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Path, App: String;
  P: Integer;
begin
  if CurUninstallStep <> usPostUninstall then
    exit;
  Path := ';' + UserPath + ';';
  App := ';' + ExpandConstant('{app}') + ';';
  P := Pos(Lowercase(App), Lowercase(Path));
  if P = 0 then
    exit;
  Delete(Path, P, Length(App) - 1);
  Path := Copy(Path, 2, Length(Path) - 2);
  RegWriteExpandStringValue(HKCU, 'Environment', 'Path', Path);
end;
