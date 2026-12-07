; Inno-Setup-Skript: Installation nur fuer den angemeldeten Benutzer, ohne Administratorrechte.
; Aufruf ueber werkzeuge/windows/build.py (uebergibt /DVersion=...)
#ifndef Version
  #error Version fehlt
#endif

[Setup]
AppId={{8E0C5B5E-3B0D-4C0B-9B36-6A5D1F0E7C42}
AppName=Schnittpult
AppVersion={#Version}
AppPublisher=Schnittpult
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\Schnittpult
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
; Laufende Programme nie zwangsweise schliessen; PrepareToInstall prueft selbst, ob alles frei ist
CloseApplications=no
SetupMutex=SchnittpultSetup
OutputDir=..\..\dist
OutputBaseFilename=Schnittpult-{#Version}-windows-setup
SetupIconFile=..\..\schnittpult\schnittpult.ico
UninstallDisplayIcon={app}\Schnittpult.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
; Schnittpult.exe zuletzt: Wer waehrend eines Updates startet, bekaeme sonst "Failed to load Python DLL"
Source: "..\..\dist\Schnittpult\*"; DestDir: "{app}"; Excludes: "\Schnittpult.exe"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\..\dist\Schnittpult\Schnittpult.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\Schnittpult"; Filename: "{app}\Schnittpult.exe"
Name: "{userdesktop}\Schnittpult"; Filename: "{app}\Schnittpult.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Schnittpult.exe"; Parameters: "--nach-update"; Description: "{cm:LaunchProgram,Schnittpult}"; Flags: nowait postinstall skipifsilent
; Stilles Update mit "Jetzt neu starten"
Filename: "{app}\Schnittpult.exe"; Parameters: "--nach-update"; Flags: nowait; Check: Neustart

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal.alt"
Type: filesandordirs; Name: "{app}\_internal.weg"
Type: files; Name: "{app}\Schnittpult.exe.alt"
Type: filesandordirs; Name: "{localappdata}\Schnittpult\updates"
Type: filesandordirs; Name: "{localappdata}\Schnittpult\instanzen"

[Code]
{ Die alte Version wird vor dem Kopieren zur Seite geschoben und bei einem Fehlschlag zurueckgeholt.
  Das Umbenennen gelingt nur, wenn kein Schnittpult mehr laeuft, vorher wird also nichts veraendert. }
function OpenProcess(Zugriff: Cardinal; Erben: Integer; Pid: Cardinal): Cardinal; external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Griff: Cardinal; Ms: Cardinal): Cardinal; external 'WaitForSingleObject@kernel32.dll stdcall';
function CloseHandle(Griff: Cardinal): Integer; external 'CloseHandle@kernel32.dll stdcall';
function MoveFile(Alt, Neu: String): Integer; external 'MoveFileW@kernel32.dll stdcall';

var
  Ordner: String;
  Gesichert, Fertig: Boolean;

function Neustart: Boolean;
begin
  Result := ExpandConstant('{param:NEUSTART|0}') = '1';
end;

procedure AufProgrammendeWarten;
var
  Pid: Integer;
  Griff: Cardinal;
begin
  Pid := StrToIntDef(ExpandConstant('{param:WARTEPID|0}'), 0);
  if Pid > 0 then begin
    Griff := OpenProcess($00100000, 0, Pid);
    if Griff <> 0 then begin
      WaitForSingleObject(Griff, 60000);
      CloseHandle(Griff);
    end;
  end;
end;

procedure AlteVersionZurueckholen;
begin
  if DirExists(Ordner + '\_internal.alt') then begin
    DelTree(Ordner + '\_internal', True, True, True);
    MoveFile(Ordner + '\_internal.alt', Ordner + '\_internal');
  end;
  if FileExists(Ordner + '\Schnittpult.exe.alt') then begin
    DeleteFile(Ordner + '\Schnittpult.exe');
    MoveFile(Ordner + '\Schnittpult.exe.alt', Ordner + '\Schnittpult.exe');
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Versuch: Integer;
begin
  Result := '';
  AufProgrammendeWarten;
  Ordner := ExpandConstant('{app}');
  DelTree(Ordner + '\_internal.weg', True, True, True);
  { Reste eines hart abgebrochenen Updates, z. B. nach Stromausfall }
  AlteVersionZurueckholen;
  if not DirExists(Ordner + '\_internal') then
    exit;
  for Versuch := 1 to 30 do begin
    if MoveFile(Ordner + '\_internal', Ordner + '\_internal.alt') <> 0 then begin
      Gesichert := True;
      break;
    end;
    Sleep(500);
  end;
  if Gesichert and FileExists(Ordner + '\Schnittpult.exe') then
    if MoveFile(Ordner + '\Schnittpult.exe', Ordner + '\Schnittpult.exe.alt') = 0 then begin
      AlteVersionZurueckholen;
      Gesichert := False;
    end;
  if not Gesichert then
    Result := 'Das Schnittpult ist noch offen. Bitte alle Schnittpult-Fenster schliessen und den Installer erneut starten.';
end;

procedure CurStepChanged(Schritt: TSetupStep);
begin
  if Schritt = ssPostInstall then begin
    Fertig := True;
    DeleteFile(Ordner + '\Schnittpult.exe.alt');
    { Erst umbenennen: ein halb geloeschter Rest darf nie als Sicherung gelten }
    if Gesichert and (MoveFile(Ordner + '\_internal.alt', Ordner + '\_internal.weg') <> 0) then
      DelTree(Ordner + '\_internal.weg', True, True, True);
  end;
end;

procedure DeinitializeSetup;
var
  Code: Integer;
begin
  if (Ordner = '') or Fertig then
    exit;
  if Gesichert then
    AlteVersionZurueckholen;
  if Neustart and FileExists(Ordner + '\Schnittpult.exe') then
    Exec(Ordner + '\Schnittpult.exe', '--nach-update', '', SW_SHOWNORMAL, ewNoWait, Code);
end;
