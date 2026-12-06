; Installer ATSA — dibangun oleh installer\build.py (jangan compile langsung tanpa StageDir).
#ifndef AppVersion
  #define AppVersion "1.2.0"
#endif
#ifndef StageDir
  #error StageDir belum diisi. Jalankan installer\build.py
#endif

[Setup]
AppId={{6E0C1F7A-4B1E-4F3A-9D3C-5A7E2B1C9F04}
AppName=ATSA
AppVersion={#AppVersion}
AppVerName=ATSA {#AppVersion}
AppPublisher=mudzofars
AppPublisherURL=https://github.com/mudzofars/-ATSA-
AppSupportURL=https://github.com/mudzofars/-ATSA-/issues
DefaultDirName={localappdata}\Programs\ATSA
DefaultGroupName=ATSA
DisableProgramGroupPage=yes
; per-user: tidak perlu admin, folder aplikasi bisa ditulisi (recordings, config, .env)
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
OutputBaseFilename=ATSA-setup-{#AppVersion}
SetupIconFile=atsa.ico
UninstallDisplayIcon={app}\atsa.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
GpuTask=Akselerasi GPU NVIDIA (unduh pustaka CUDA ±1,5 GB saat instalasi; transkripsi real-time dengan model besar)
GpuGroup=Kartu grafis NVIDIA terdeteksi:
GpuStatus=Mengunduh pustaka CUDA (±1,5 GB), mohon tunggu...
RunNow=Jalankan ATSA sekarang
Consent=Penting: rekam hanya dengan izin dosen/semua peserta, dan ikuti aturan kampus/kantor.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "gpu"; Description: "{cm:GpuTask}"; GroupDescription: "{cm:GpuGroup}"; Check: HasNvidia

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; .env hanya dibuat bila belum ada (tidak menimpa API key saat update)
Source: "{#StageDir}\.env.example"; DestDir: "{app}"; DestName: ".env"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{group}\ATSA"; Filename: "{app}\python\pythonw.exe"; Parameters: "app.py"; WorkingDir: "{app}"; IconFilename: "{app}\atsa.ico"
Name: "{group}\ATSA (mode debug, dengan konsol)"; Filename: "{app}\ATSA.bat"; WorkingDir: "{app}"; IconFilename: "{app}\atsa.ico"
Name: "{group}\Folder rekaman"; Filename: "{app}\recordings"
Name: "{group}\Atur API key (.env)"; Filename: "notepad.exe"; Parameters: """{app}\.env"""
Name: "{group}\{cm:UninstallProgram,ATSA}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\ATSA"; Filename: "{app}\python\pythonw.exe"; Parameters: "app.py"; WorkingDir: "{app}"; IconFilename: "{app}\atsa.ico"; Tasks: desktopicon

[Dirs]
Name: "{app}\recordings"; Flags: uninsneveruninstall

[Run]
Filename: "{app}\python\python.exe"; Parameters: "-m pip install --disable-pip-version-check --no-warn-script-location nvidia-cublas-cu12 ""nvidia-cudnn-cu12==9.*"""; WorkingDir: "{app}"; StatusMsg: "{cm:GpuStatus}"; Flags: runhidden waituntilterminated; Tasks: gpu; Check: not CudaInstalled
Filename: "{app}\python\pythonw.exe"; Parameters: "app.py"; WorkingDir: "{app}"; Description: "{cm:RunNow}"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; hapus file runtime (termasuk pustaka CUDA & cache Python); rekaman, config.json, .env tetap disimpan
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\atsa\__pycache__"
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]
function HasNvidia: Boolean;
begin
  Result := FileExists(ExpandConstant('{sys}\nvidia-smi.exe'));
end;

// Update: pustaka CUDA (±2 GB) dari instalasi sebelumnya tidak dihapus, jadi tidak perlu diunduh ulang.
function CudaInstalled: Boolean;
begin
  Result := DirExists(ExpandConstant('{app}\python\Lib\site-packages\nvidia\cublas')) and
            DirExists(ExpandConstant('{app}\python\Lib\site-packages\nvidia\cudnn'));
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpReady then
    WizardForm.ReadyMemo.Lines.Add(#13#10 + CustomMessage('Consent'));
end;
