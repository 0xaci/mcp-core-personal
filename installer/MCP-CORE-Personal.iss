; MCP-CORE Personal — Inno Setup kurulum betigi (gelismis + kalintisiz kaldirma)
;
; Derleme (proje kokunden, surum disaridan gecirilir):
;   ISCC.exe installer\MCP-CORE-Personal.iss /DAppVersion=2.1.2
; ya da: build_installer.bat  (EXE + sihirbaz gorselleri + setup uretir)
;
; Onkosul: Inno Setup 6.3+ (yalniz BUILD makinesinde; calisma-zamani
; bagimliligi DEGIL). Cikti: dist\MCP-CORE-Personal-Setup-<surum>.exe
;
; Kaldirma: dosyalar silinmeden ONCE ayni EXE '--purge' moduyla calistirilir;
; tasinmis veri dizini, baska diske tasinmis mcps klasoru ve dis AI istemci
; config'leri (Claude Desktop/Code, Cursor, Codex) kalintisiz temizlenir.
; Kullaniciya sorulur: Evet = tam temizlik, Hayir = veri+baglanti korunur,
; Vazgec = kaldirma iptal.

#ifndef AppVersion
  #define AppVersion "2.1.2"
#endif
#define AppName "MCP-CORE Personal"
; AppExe = .NET WebView2 launcher (kullanici bunu acar). Python backend bu
; exe'ye GOMULU; launcher calismada cikartip baslatir, --purge'u de iletir.
#define AppExe "MCP-CORE-Personal.exe"
#define AppPublisher "MCP-CORE"
; AppUserModelID: calisan surec (run.py set_windows_app_id) ile AYNI olmali;
; Windows taskbar ikonunu bu kimlikle kisayola (ikon) baglar.
#define AppUserModelID "com.mcpcore.personal"

[Setup]
AppId={{B7E9F3A2-1C4D-4E6F-9A8B-2D5C7E1F3A6B}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL=https://mcpcorestudio.com
AppSupportURL=https://mcpcorestudio.com/docs.php
AppUpdatesURL=https://mcpcorestudio.com/download.php
AppComments=Local-first MCP yonetim uygulamasi: ara, kur, tek gateway URL ile AI uygulamalarina bagla.
; Karsilama sayfasi ACIK: taze kurulumda urun tanitimi, guncellemede
; "vX -> vY guncellenecek" bilgisi gosterilir (profesyonel akis).
DisableWelcomePage=no
DefaultDirName={autopf}\MCP-CORE Personal
DefaultGroupName=MCP-CORE Personal
DisableProgramGroupPage=auto
AllowNoIcons=yes
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExe}
SetupIconFile=..\assets\icon.ico
WizardStyle=modern
; Dil secim penceresini DAIMA goster: kullanici dili secsin, lisans sozlesmesi
; ve sihirbaz metinleri o dilde gelsin (sistem TR olsa da EN secilebilsin).
ShowLanguageDialog=yes
WizardImageFile=wizard.bmp
WizardSmallImageFile=wizard-small.bmp
WizardImageStretch=yes
Compression=lzma2
SolidCompression=yes
; Kapsam: sihirbaz "tum kullanicilar / yalniz ben" sorar (admin -> Program
; Files; per-user -> %LOCALAPPDATA%\Programs). Varsayilan: yalniz ben.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
; Yalniz 64-bit; uyumsuz mimaride temiz reddeder.
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=MCP-CORE-Personal-Setup-{#AppVersion}
SetupLogging=yes
; Yeniden kurulum/yukseltmede onceki secimleri hatirla.
UsePreviousAppDir=yes
UsePreviousGroup=yes
UsePreviousLanguage=yes
UsePreviousPrivileges=yes
UsePreviousTasks=yes
; Iki kurulum sihirbazinin ayni anda calismasini engelle.
SetupMutex=MCPCorePersonalSetup
; Calisan ornegi kurulum/kaldirma oncesi tespit/kapatma (run.py mutex'i).
CloseApplications=yes
RestartApplications=no
; Calisan ornek tespiti: backend (run.py mutex'i MCPCorePersonal) + .NET launcher
; (SingleInstanceService mutex'i Local\MCPCorePersonal). Ikisinden biri varsa
; kurulum/kaldirma "calisiyor" kabul eder.
AppMutex=MCPCorePersonal,Local\MCPCorePersonal
; Setup.exe dosya ozellikleri (Windows "Ayrintilar" sekmesi).
VersionInfoVersion={#AppVersion}.0
VersionInfoProductVersion={#AppVersion}.0
VersionInfoCompany={#AppPublisher}
VersionInfoProductName={#AppName}
VersionInfoDescription={#AppName} kurulum

[Languages]
; LicenseFile (dile gore): kurulum once SECILEN DILDEKI MIT lisansini gosterip kabul
; ister. Her iki dosya da installer\ icinde (BOM'lu UTF-8); yol .iss kaynak
; dizinine goredir. (LICENSE-en.txt, kok LICENSE.txt'in birebir kopyasidir.)
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"; LicenseFile: "LICENSE-tr.txt"
Name: "english"; MessagesFile: "compiler:Default.isl"; LicenseFile: "LICENSE-en.txt"

[CustomMessages]
turkish.StartupTask=Windows acilisinda baslat
english.StartupTask=Start on Windows startup
turkish.UninstallIcon=MCP-CORE Personal'i Kaldir
english.UninstallIcon=Uninstall MCP-CORE Personal
turkish.DotNetMissing=.NET Masaustu Runtime indirilemedi. Uygulama bu bilesen olmadan calisamaz. Internet baglantinizi kontrol edip tekrar deneyin veya Desktop Runtime'i elle kurduktan sonra kurulumu yeniden baslatin:%nhttps://dotnet.microsoft.com/download/dotnet
english.DotNetMissing=The .NET Desktop Runtime could not be downloaded. The application cannot run without it. Check your connection and retry, or install the Desktop Runtime manually and restart setup:%nhttps://dotnet.microsoft.com/download/dotnet
turkish.DotNetInstallFail=.NET Masaustu Runtime kurulumu tamamlanamadi veya dogrulanamadi. Kurulum devam edemez. Runtime'i elle kurup tekrar deneyin:%nhttps://dotnet.microsoft.com/download/dotnet
english.DotNetInstallFail=The .NET Desktop Runtime installation did not complete or could not be verified. Setup cannot continue. Install the runtime manually and retry:%nhttps://dotnet.microsoft.com/download/dotnet
turkish.PurgeQuestion=Tum MCP-CORE verinizi (kurulu MCP'ler, ayarlar, gecmis) ve AI uygulama baglantilarini (Claude, Cursor, Codex...) da kaldirayim mi?%n%nEvet   = tam kaldirma, hicbir kalinti birakilmaz.%nHayir  = yalniz program kaldirilir; veriniz ve baglantilariniz korunur.%nVazgec = kaldirmayi iptal et.
english.PurgeQuestion=Also remove all your MCP-CORE data (installed MCPs, settings, history) and AI app connections (Claude, Cursor, Codex...)?%n%nYes    = full removal, nothing left behind.%nNo     = only the program is removed; your data and connections are kept.%nCancel = abort uninstall.
turkish.PrereqTitle=Gerekli bilesenler hazirlaniyor
english.PrereqTitle=Preparing required components
turkish.PrereqDesc=Uygulamanin calismasi icin gereken bilesenler (WebView2 ve .NET Masaustu Runtime) indiriliyor. Bu islem internet hizina gore birkac dakika surebilir.
english.PrereqDesc=Downloading the components the app needs to run (WebView2 and the .NET Desktop Runtime). This can take a few minutes depending on your connection.
turkish.WebView2Downloading=WebView2 Runtime indiriliyor (uygulama penceresi icin gerekli)...
english.WebView2Downloading=Downloading WebView2 Runtime (required for the app window)...
turkish.WebView2DownloadFail=WebView2 Runtime indirilemedi. Internet baglantinizi kontrol edip tekrar deneyin ya da runtime'i elle kurun:%nhttps://developer.microsoft.com/microsoft-edge/webview2/
english.WebView2DownloadFail=Could not download the WebView2 Runtime. Check your internet connection and retry, or install it manually:%nhttps://developer.microsoft.com/microsoft-edge/webview2/
turkish.WebView2InstallFail=WebView2 Runtime kurulamadi. Uygulama penceresi WebView2 olmadan acilmaz. Lutfen runtime'i elle kurun:%nhttps://developer.microsoft.com/microsoft-edge/webview2/
english.WebView2InstallFail=Could not install the WebView2 Runtime. The app window cannot open without it. Please install the runtime manually:%nhttps://developer.microsoft.com/microsoft-edge/webview2/
turkish.PrereqSignatureFail=Indirilen %1 dosyasinin Microsoft Authenticode imzasi dogrulanamadi. Guvenlik icin dosya calistirilmadi. Internet veya proxy ayarlarinizi kontrol edip yeniden deneyin.
english.PrereqSignatureFail=The Microsoft Authenticode signature of the downloaded %1 file could not be verified. The file was not run for your safety. Check your network or proxy settings and retry.
turkish.UserModeDirRejected=Yalniz-ben (kullanici) kurulumunda bu klasor kullanilamaz: Program Files, ProgramData, Windows sistem klasorleri, ag yollari ve OneDrive klasorleri gecersizdir. Lutfen %LOCALAPPDATA% altinda bir klasor secin (varsayilan onerilir) ya da kuruluma "tum kullanicilar icin" yonetici olarak yeniden baslayin.
english.UserModeDirRejected=This folder cannot be used for a current-user install: Program Files, ProgramData, Windows system folders, network paths and OneDrive folders are not allowed. Please pick a folder under %LOCALAPPDATA% (the default is recommended) or restart setup as administrator for an all-users install.
turkish.UpgradeWelcome=Bilgisayarinizda MCP-CORE Personal %1 kurulu.%n%nBu sihirbaz uygulamayi %2 surumune GUNCELLEYECEK. Verileriniz, kurulu MCP'leriniz ve AI baglantilariniz korunur.%n%nDevam etmek icin Ileri'ye tiklayin.
english.UpgradeWelcome=MCP-CORE Personal %1 is already installed on this computer.%n%nThis wizard will UPDATE the app to version %2. Your data, installed MCPs and AI connections are preserved.%n%nClick Next to continue.
turkish.PrepTitle2=Kuruluma hazirlaniyor
english.PrepTitle2=Preparing to install
turkish.PrepDesc2=Onceki surum kapatilip guncellemeye hazirlaniyor; bu islem birkac saniye surebilir.
english.PrepDesc2=Closing the previous version and preparing the update; this can take a few seconds.
turkish.ClosingRunningApp=Calisan MCP-CORE Personal kapatiliyor...
english.ClosingRunningApp=Closing the running MCP-CORE Personal...
turkish.CleaningOldVersion=Onceki surum temiz kapatiliyor (veriler korunur)...
english.CleaningOldVersion=Gracefully stopping the previous version (your data is kept)...
turkish.UninstallClosing=Calisan uygulama ve MCP surecleri kapatiliyor...
english.UninstallClosing=Closing the running app and MCP processes...
turkish.UninstallPurging=Uygulama bilesenleri kaldiriliyor; bu islem biraz surebilir...
english.UninstallPurging=Removing application components; this can take a while...
turkish.DowngradeWarning=Bilgisayarinizda daha YENI bir surum kurulu: %1. Bu kurulum %2 surumune GERI DONDURUR.%n%nEski surume donmek onerilmez ve veri uyumsuzluguna yol acabilir. Yine de devam edilsin mi?
english.DowngradeWarning=A NEWER version is already installed: %1. This setup would DOWNGRADE it to %2.%n%nDowngrading is not recommended and may cause data incompatibilities. Continue anyway?

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "startupicon"; Description: "{cm:StartupTask}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

; Uygulama verisi ve runtime'lar %LOCALAPPDATA% altinda kullanici-bazli
; olusturulur. Program Files altina Users:Modify vermek farkli Windows
; hesaplarinin ayni MCP sirlarini okuyup degistirmesine izin veriyordu.
; Eski {app}\data gercek veri iceriyorsa backend yukseltmede onu korur.

[Files]
; TEK exe: .NET WebView2 launcher + GOMULU Python backend (build_exe.ps1).
; Backend calismada LocalAppData'ya cikar; ayri dosya paketlenmez.
Source: "..\dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
; Power-Boost yoneticisi ayri konsol EXE'sidir. Kurulu MCP'lere dogrulanmis
; extension descriptor'i ekler ve calisan hedefi yeniden kesfettirir.
Source: "..\dist\MCP-Power-Boost.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; --open: uygulama calismiyorsa baslatir, calisiyorsa mevcut paneli acar (tek
; kopya). Boylece kisayola tekrar tiklamak ikinci bozuk ornek olusturmaz.
Name: "{group}\MCP-CORE Personal"; Filename: "{app}\{#AppExe}"; Parameters: "--open"; IconFilename: "{app}\{#AppExe}"; AppUserModelID: "{#AppUserModelID}"
Name: "{group}\MCP-CORE Power-Boost"; Filename: "{app}\MCP-Power-Boost.exe"; IconFilename: "{app}\MCP-Power-Boost.exe"
Name: "{group}\{cm:UninstallIcon}"; Filename: "{uninstallexe}"; IconFilename: "{app}\{#AppExe}"
Name: "{autodesktop}\MCP-CORE Personal"; Filename: "{app}\{#AppExe}"; Parameters: "--open"; IconFilename: "{app}\{#AppExe}"; AppUserModelID: "{#AppUserModelID}"; Tasks: desktopicon
; Acilista tarayici patlatmasin diye --background ile baslar (tepsi simgesi
; kalir). Kapsama gore per-user / tum-kullanici Baslangic klasoru ({autostartup}).
Name: "{autostartup}\MCP-CORE Personal"; Filename: "{app}\{#AppExe}"; Parameters: "--background"; IconFilename: "{app}\{#AppExe}"; AppUserModelID: "{#AppUserModelID}"; Tasks: startupicon

[Run]
; runasoriginaluser: per-machine (yukseltilmis) kurulumda bile uygulamayi
; KURULUMU BASLATAN (yonetici olmayan) kullanici olarak baslat — boylece ilk
; acilista %LOCALAPPDATA% altindaki veri dogru kullanici profiline yazilir.
Filename: "{app}\{#AppExe}"; Parameters: "--lang {code:AppLangCode}"; Description: "{cm:LaunchProgram,MCP-CORE Personal}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallDelete]
; Installer'in yazdigi kalici kurulum modu isareti (program dosyasi, veri degil).
Type: files; Name: "{app}\install-mode.txt"
; Inno kendi kurdugu dosyalari zaten kaldirir. {app} keyfi secilebildigi icin
; burada filesandordirs ile tum agaci silmek kullanicinin ilgisiz dosyalarini
; yok edebilirdi; uygulama verileri yalniz asagidaki sahipli koklerden silinir.
Type: filesandordirs; Name: "{%USERPROFILE}\.mcp-core-personal"; Check: WantFullPurge
; Paylasilan makine koku: yonetilen runtime'lar + runtime durumu (lock).
Type: filesandordirs; Name: "{commonappdata}\MCP-CORE Personal"; Check: WantFullPurge
; Launcher'in tek-exe'den cikardigi backend onbellegi (PROGRAM dosyasi, veri
; DEGIL) — purge secilmese de HER kaldirmada temizlenir; eskiden kaliyordu
; ("tam kaldirma yapmiyor" sikayetinin ana kalintisi).
Type: filesandordirs; Name: "{localappdata}\MCPCorePersonal"
; Kullanici-modu veri koku (data/runtimes/updates/logs) — yalniz tam temizlik.
Type: filesandordirs; Name: "{localappdata}\MCP-CORE Personal"; Check: WantFullPurge

[Code]
const
  // WebView2 Evergreen Bootstrapper (Microsoft kalici fwlink). Kucuk indirici;
  // cihaz mimarisine uygun runtime'i indirir.
  WebView2BootstrapperUrl = 'https://go.microsoft.com/fwlink/p/?LinkId=2124703';
  // WebView2 Runtime resmi istemci kimligi (EdgeUpdate Clients altinda 'pv').
  WebView2ClientId = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  // .NET 8 (LTS) Masaustu Runtime — Microsoft kalici aka.ms baglantisi; kanaldaki
  // en guncel 8.0.x windowsdesktop runtime'ina yonlendirir (x64). Exe framework-
  // dependent oldugu icin gerekir; installer otomatik kurar (kullanici indirmez).
  DotNetDesktopRuntimeUrl = 'https://aka.ms/dotnet/8.0/windowsdesktop-runtime-win-x64.exe';
  // Onceki kurulum kaydi (Inno standart uninstall anahtari: AppId + '_is1').
  UninstKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{B7E9F3A2-1C4D-4E6F-9A8B-2D5C7E1F3A6B}_is1';

var
  PurgeArgs: String;
  // Gerekli runtime'larin GORUNUR indirme sayfasi (pencere kilitlenmesin).
  DownloadPage: TDownloadWizardPage;
  // Onceki surumu kapatma/temizleme adiminin GORUNUR ilerleme sayfasi
  // ("donuyor gibi" izlenimini onler).
  PrepPage: TOutputProgressWizardPage;

// Kurulu onceki surumun numarasi (yoksa bos). HKLM (machine) + HKCU (user)
// kayitlarinin ikisi de denenir; kurulum kapsami degismis olabilir.
function PreviousVersion(): String;
var
  v: String;
begin
  Result := '';
  if RegQueryStringValue(HKLM, UninstKey, 'DisplayVersion', v) then
    Result := v
  else if RegQueryStringValue(HKCU, UninstKey, 'DisplayVersion', v) then
    Result := v;
end;

// Bu calisma bir GUNCELLEME mi (onceki kurulum kayitli mi)? Sihirbaz akisi,
// onceki-surum temizligi ve karsilama metni buna gore degisir.
function IsUpgrade(): Boolean;
begin
  Result := PreviousVersion() <> '';
end;

// Uygulama SU AN calisiyor mu? (backend run.py mutex'i + .NET launcher
// mutex'i). Calismiyorsa taskkill/bekleme HIC yapilmaz -> taze kurulumda
// sihirbaz aninda acilir ("donuyor" sikayetinin ana nedeni).
function IsAppRunning(): Boolean;
begin
  Result := CheckForMutexes('MCPCorePersonal')
    or CheckForMutexes('Local\MCPCorePersonal');
end;

// Calisan uygulamayi ZORLA sonlandir (image-name; yol gerekmez). Uygulama bir
// TRAY uygulamasidir: kapatma istegi gelince cikmaz, tepsiye kuculur; bu yuzden
// restart-manager/AppMutex onu kapatamaz ve exe kilitli kalir -> guncelleme/
// kurulum "dosya degistirilemiyor" ile basarisiz olur. Cozum: surecleri (launcher
// + gomulu backend + olasi eski kopya) taskkill /F /T ile kesin sonlandirip
// kilitleri ve mutex'i serbest birakmak. Best-effort; sonuc yoksayilir.
// HIZLI YOL: uygulama calismiyorsa hicbir sey yapmadan doner (bekleme yok).
procedure ForceKillRunningApp();
var
  rc: Integer;
begin
  if not IsAppRunning() then
    Exit;
  Exec(ExpandConstant('{sys}\taskkill.exe'),
    '/IM {#AppExe} /F /T', '', SW_HIDE, ewWaitUntilTerminated, rc);
  Exec(ExpandConstant('{sys}\taskkill.exe'),
    '/IM mcp-core-backend.exe /F /T', '', SW_HIDE, ewWaitUntilTerminated, rc);
  // OS handle/kilit ve named-mutex serbest birakana kadar kisa bekleme.
  Sleep(1200);
end;

// Surum karsilastirma: '2.0.10' > '2.0.2' dogru siralansin (parca parca sayi).
function CompareVersions(const A, B: String): Integer;
var
  pa, pb: TArrayOfString;
  i, na, nb, count: Integer;
begin
  pa := StringSplit(A, ['.'], stAll);
  pb := StringSplit(B, ['.'], stAll);
  count := GetArrayLength(pa);
  if GetArrayLength(pb) > count then
    count := GetArrayLength(pb);
  for i := 0 to count - 1 do
  begin
    na := 0; nb := 0;
    if i < GetArrayLength(pa) then na := StrToIntDef(Trim(pa[i]), 0);
    if i < GetArrayLength(pb) then nb := StrToIntDef(Trim(pb[i]), 0);
    if na <> nb then
    begin
      if na > nb then Result := 1 else Result := -1;
      Exit;
    end;
  end;
  Result := 0;
end;

// EN ERKEN kod olayi: (1) DOWNGRADE korumasi — kurulu surum daha yeniyse
// kullanici ACIKCA onaylamadan devam edilmez (varsayilan: vazgec);
// (2) AppMutex kontrolu ve dosya kopyalama ONCESINDE calisan kopyayi
// sonlandir. Boylece "eski uygulama kapanmadi" hatasi olusmaz ve mutex
// temizlendigi icin AppMutex de bloklamaz.
function InitializeSetup(): Boolean;
var
  prev: String;
begin
  prev := PreviousVersion();
  if (prev <> '') and (CompareVersions(prev, '{#AppVersion}') > 0) then
  begin
    // NOT: `[` satir basinda OLMAMALI (ISPP bolum etiketi sanir).
    if MsgBox(FmtMessage(ExpandConstant(
        '{cm:DowngradeWarning}'), [prev, '{#AppVersion}']),
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then
    begin
      Result := False;
      Exit;
    end;
  end;
  ForceKillRunningApp();
  Result := True;
end;

// Sihirbazda secilen dili uygulamaya gecir (ilk acilis varsayilani).
function AppLangCode(Param: String): String;
begin
  if ActiveLanguage() = 'turkish' then
    Result := 'tr'
  else
    Result := 'en';
end;

// WebView2 Runtime kurulu mu? Per-machine (HKLM, 64-bit ->
// WOW6432Node) veya per-user (HKCU) EdgeUpdate kaydinda bos olmayan 'pv'.
function IsWebView2RuntimeInstalled(): Boolean;
var
  pv: String;
begin
  Result :=
    (RegQueryStringValue(HKLM,
      'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WebView2ClientId,
      'pv', pv) and (pv <> '') and (pv <> '0.0.0.0')) or
    (RegQueryStringValue(HKLM,
      'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WebView2ClientId,
      'pv', pv) and (pv <> '') and (pv <> '0.0.0.0')) or
    (RegQueryStringValue(HKCU,
      'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WebView2ClientId,
      'pv', pv) and (pv <> '') and (pv <> '0.0.0.0'));
end;

// Verilen 'shared\Microsoft.WindowsDesktop.App' dizini altinda major>=8 bir
// surum klasoru var mi? (RollForward=Major: 8/9/10/... hepsi uygundur.)
function HasDesktopRuntimeUnder(baseDir: String): Boolean;
var
  fr: TFindRec;
  dot, major: Integer;
begin
  Result := False;
  if not DirExists(baseDir) then
    Exit;
  if FindFirst(baseDir + '\*', fr) then
  begin
    try
      repeat
        if ((fr.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0)
            and (fr.Name <> '.') and (fr.Name <> '..') then
        begin
          dot := Pos('.', fr.Name);
          if dot > 1 then
          begin
            major := StrToIntDef(Copy(fr.Name, 1, dot - 1), 0);
            if (major >= 8)
                and FileExists(baseDir + '\' + fr.Name + '\WindowsBase.dll')
                and FileExists(baseDir + '\' + fr.Name + '\PresentationFramework.dll') then
            begin
              Result := True;
              Break;
            end;
          end;
        end;
      until not FindNext(fr);
    finally
      FindClose(fr);
    end;
  end;
end;

// .NET Masaustu Runtime (>=8) kurulu mu? 64-bit Program Files (mod fark etmeden
// {commonpf64}) ve per-user dotnet konumu kontrol edilir (eski {commonpf} 32-bit
// moda dusup yanlis negatif verebiliyordu -> gereksiz indirme).
function IsDotNetDesktopRuntimePresent(): Boolean;
begin
  Result :=
    HasDesktopRuntimeUnder(ExpandConstant(
      '{commonpf64}\dotnet\shared\Microsoft.WindowsDesktop.App')) or
    HasDesktopRuntimeUnder(ExpandConstant(
      '{localappdata}\Microsoft\dotnet\shared\Microsoft.WindowsDesktop.App'));
end;

// Indirme sayfasini olustur (GORUNUR ilerleme; mesaj dongusunu pompalar ->
// setup penceresi KILITLENMEZ). DownloadTemporaryFile senkron blokluyordu.
// Ek: onceki-surum kapatma/temizleme icin ilerleme sayfasi + guncellemede
// karsilama metni "vX -> vY guncellenecek" olarak ozellesir.
procedure InitializeWizard();
begin
  DownloadPage := CreateDownloadPage(
    ExpandConstant('{cm:PrereqTitle}'),
    ExpandConstant('{cm:PrereqDesc}'), nil);
  PrepPage := CreateOutputProgressPage(
    ExpandConstant('{cm:PrepTitle2}'),
    ExpandConstant('{cm:PrepDesc2}'));
  // NOT: Pascal dizi literali `[` YENI SATIR basinda OLMAMALI — Inno on
  // islemcisi `[` ile baslayan satiri bolum etiketi sanir (Invalid section tag).
  if IsUpgrade() then
    WizardForm.WelcomeLabel2.Caption := FmtMessage(ExpandConstant(
      '{cm:UpgradeWelcome}'), [PreviousVersion(), '{#AppVersion}']);
end;

// GUNCELLEMEDE gereksiz sayfalari atla: lisans zaten kabul edilmis, dizin/
// grup/gorevler onceki secimlerden gelir (UsePrevious*=yes). Boylece update
// "Ileri -> Kur" kadar kisa ve profesyonel bir akis olur; taze kurulum tum
// sayfalari gorur.
function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := IsUpgrade() and (
    (PageID = wpLicense) or (PageID = wpSelectDir)
    or (PageID = wpSelectProgramGroup) or (PageID = wpSelectTasks));
end;

// Tek dosyayi gorunur ilerlemeyle {tmp}'e indir. Basarili -> True.
function DownloadOne(const Url, FileName: String): Boolean;
begin
  DownloadPage.Clear;
  DownloadPage.Add(Url, FileName, '');
  Result := True;
  try
    DownloadPage.Download;
  except
    Result := False;
  end;
end;

// Dinamik "latest" prerequisite URL'lerinde sabit SHA-256 kullanilamaz. TLS'e
// ek olarak Windows trust zincirini ve Microsoft signer kimligini PowerShell
// Get-AuthenticodeSignature ile dogrula. Dosya yolu komuta tek-tirnak literal
// olarak girer; kullanici adindaki tek tirnak iki katina cikarilarak escape edilir.
function PowerShellSingleQuote(const Value: String): String;
begin
  Result := Value;
  StringChangeEx(Result, '''', '''''', True);
end;

function HasTrustedMicrosoftSignature(const FileName: String): Boolean;
var
  rc: Integer;
  cmd: String;
begin
  cmd := '-NoLogo -NoProfile -NonInteractive -Command "' +
    '$s=Get-AuthenticodeSignature -LiteralPath ''' +
    PowerShellSingleQuote(FileName) +
    '''; if ($s.Status -ne ''Valid'' -or $s.SignerCertificate.Subject ' +
    '-notlike ''*O=Microsoft Corporation*'') { exit 1 }"';
  Result := Exec(
    ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    cmd, '', SW_HIDE, ewWaitUntilTerminated, rc) and (rc = 0);
end;

// Yalniz-ben (per-user) kurulumunda GECERSIZ hedef klasorler:
// Program Files, ProgramData, Windows sistem klasorleri, UNC ag yollari ve
// OneDrive. Makine (admin) kurulumunda Program Files serbesttir.
function IsUnsafeUserModeDir(dir: String): Boolean;
var
  d, pf64, pf86, pd, win, od: String;
begin
  d := AnsiLowercase(AddBackslash(ExpandFileName(dir)));
  pf64 := AnsiLowercase(AddBackslash(ExpandConstant('{commonpf64}')));
  pf86 := AnsiLowercase(AddBackslash(ExpandConstant('{commonpf32}')));
  pd := AnsiLowercase(AddBackslash(ExpandConstant('{commonappdata}')));
  win := AnsiLowercase(AddBackslash(ExpandConstant('{win}')));
  Result := (Pos('\\', dir) = 1)                      // UNC ag yolu
    or (Pos(pf64, d) = 1) or (Pos(pf86, d) = 1)       // Program Files
    or (Pos(pd, d) = 1)                                // ProgramData
    or (Pos(win, d) = 1)                               // Windows
    or (Pos('\onedrive\', d) > 0);                     // OneDrive
  if not Result then
  begin
    od := AnsiLowercase(GetEnv('OneDrive'));
    if (od <> '') and (Pos(AddBackslash(od), d) = 1) then
      Result := True;
  end;
end;

// "Kur"a basilinca (wpReady): eksik runtime'lari GORUNUR sayfayla indirip kur.
// Kullanici ekstra indirme YAPMAZ. WebView2 kritik (indirilemez/kurulamazsa
// kuruluma izin verme); .NET Desktop Runtime da zorunludur ve basarisizligi
// kurulumu durdurur. Boylece "kuruldu ama acilmiyor" durumu uretilmez.
// 3010=restart gerek, 1638/1641=zaten kurulu/yeni surum -> basari kabul edilir.
// wpSelectDir'de per-user kurulum icin hedef klasor DOGRULANIR: Program Files/
// ProgramData/Windows/ag/OneDrive reddedilir.
function NextButtonClick(CurPageID: Integer): Boolean;
var
  rc: Integer;
  needWv2, needNet, wv2dl, netdl: Boolean;
  f: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    if (not IsAdminInstallMode()) and IsUnsafeUserModeDir(WizardDirValue) then
    begin
      MsgBox(ExpandConstant('{cm:UserModeDirRejected}'), mbError, MB_OK);
      Result := False;
    end;
    Exit;
  end;
  if CurPageID <> wpReady then
    Exit;

  needWv2 := not IsWebView2RuntimeInstalled();
  needNet := not IsDotNetDesktopRuntimePresent();
  if (not needWv2) and (not needNet) then
    Exit;

  wv2dl := False;
  netdl := False;
  // --- Indirme (gorunur ilerleme sayfasi) ---
  DownloadPage.Show;
  try
    if needWv2 then
    begin
      wv2dl := DownloadOne(WebView2BootstrapperUrl,
        'MicrosoftEdgeWebview2Setup.exe');
      if not wv2dl then
      begin
        MsgBox(ExpandConstant('{cm:WebView2DownloadFail}'), mbError, MB_OK);
        Result := False;
        Exit;   // finally DownloadPage.Hide calisir
      end;
    end;
    if needNet then
    begin
      netdl := DownloadOne(DotNetDesktopRuntimeUrl, 'windowsdesktop-runtime.exe');
      if not netdl then
      begin
        MsgBox(ExpandConstant('{cm:DotNetMissing}'), mbError, MB_OK);
        Result := False;
        Exit;   // finally DownloadPage.Hide calisir
      end;
    end;
  finally
    DownloadPage.Hide;
  end;

  // --- Kurulum (indirme sayfasi gizli; kurucular kendi UI'sini gosterir) ---
  if needWv2 and wv2dl then
  begin
    f := ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe');
    if not HasTrustedMicrosoftSignature(f) then
    begin
      MsgBox(FmtMessage(ExpandConstant('{cm:PrereqSignatureFail}'), ['WebView2 Runtime']),
        mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if (not Exec(f, '/silent /install', '', SW_SHOW, ewWaitUntilTerminated, rc))
        or ((rc <> 0) and (rc <> 3010) and (rc <> 1641)) then
    begin
      MsgBox(ExpandConstant('{cm:WebView2InstallFail}'), mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if not IsWebView2RuntimeInstalled() then
    begin
      MsgBox(ExpandConstant('{cm:WebView2InstallFail}'), mbError, MB_OK);
      Result := False;
      Exit;
    end;
  end;
  if needNet then
  begin
    f := ExpandConstant('{tmp}\windowsdesktop-runtime.exe');
    if not HasTrustedMicrosoftSignature(f) then
    begin
      MsgBox(FmtMessage(ExpandConstant('{cm:PrereqSignatureFail}'), ['.NET Desktop Runtime']),
        mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if (not Exec(f, '/install /passive /norestart', '', SW_SHOW,
          ewWaitUntilTerminated, rc))
        or ((rc <> 0) and (rc <> 3010) and (rc <> 1638) and (rc <> 1641)) then
    begin
      MsgBox(ExpandConstant('{cm:DotNetInstallFail}'), mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if not IsDotNetDesktopRuntimePresent() then
    begin
      MsgBox(ExpandConstant('{cm:DotNetInstallFail}'), mbError, MB_OK);
      Result := False;
      Exit;
    end;
  end;
end;

// Kurulum bitince SECILEN MODU kalici isarete yaz: {app}\install-mode.txt
// ("machine" ya da "user"). Launcher bunu MCPCORE_INSTALL_MODE env'i olarak
// backend'e bildirir; backend yol cozumunu bu KALICI secime gore yapar
// (konumdan sezgisel turetim yalniz fallback'tir).
procedure CurStepChanged(CurStep: TSetupStep);
var
  mode: String;
begin
  if CurStep = ssPostInstall then
  begin
    if IsAdminInstallMode() then
      mode := 'machine'
    else
      mode := 'user';
    if not SaveStringToFile(
        ExpandConstant('{app}\install-mode.txt'), mode, False) then
      Log('install-mode.txt yazilamadi (mod: ' + mode + ')');
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
  ExePath: String;
begin
  Result := '';
  // TAZE kurulumda yapilacak is yok: onceki surum de calisan kopya da yoksa
  // purge/taskkill HIC calismaz (eskiden her kurulumda kosuyor ve sihirbaz
  // "donuyor" gibi gorunuyordu). Guncellemede GORUNUR ilerleme sayfasiyla
  // once graceful purge (--keep-data: MCP cocuklarini temiz durdur, veriyi
  // KORU), ardindan zorla kapatma garantisi calisir.
  if not (IsUpgrade() or IsAppRunning()) then
    Exit;
  PrepPage.SetText(ExpandConstant('{cm:ClosingRunningApp}'), '');
  PrepPage.SetProgress(0, 100);
  PrepPage.Show;
  try
    ForceKillRunningApp();
    PrepPage.SetProgress(40, 100);
    ExePath := ExpandConstant('{app}\{#AppExe}');
    if FileExists(ExePath) then
    begin
      PrepPage.SetText(ExpandConstant('{cm:CleaningOldVersion}'), '');
      Exec(ExePath, '--purge --keep-data', '', SW_HIDE,
        ewWaitUntilTerminated, ResultCode);
    end;
    PrepPage.SetProgress(80, 100);
    // Dosya kopyalama ONCESI son garanti: --purge'un actigi gecici backend
    // dahil tum kopyalari ZORLA kapat (exe kilidi kalmasin -> guncelleme
    // basarisiz olmaz). IsAppRunning() guard'i sayesinde bosuna beklemez.
    ForceKillRunningApp();
    PrepPage.SetProgress(100, 100);
  finally
    PrepPage.Hide;
  end;
  // Not: gerekli runtime'lar (WebView2 + .NET Masaustu) wpReady'de GORUNUR indirme
  // sayfasiyla zaten indirilip kuruldu (NextButtonClick); burada tekrar yapilmaz.
end;

// Kaldirma basinda sor: veri + AI baglantilari da gitsin mi? (Vazgec iptal)
// Metin kurulum-zamani secilen dilde (CustomMessages).
function InitializeUninstall(): Boolean;
var
  Answer: Integer;
begin
  // Kurumsal/otomatik kaldirma (/SILENT veya /VERYSILENT) gorunmez bir MsgBox
  // arkasinda asilmamali. Guvenli varsayilan: programi kaldir, kullanici
  // verisini koru. Tam veri silme interaktif akista acik onay gerektirir.
  if UninstallSilent() then
  begin
    PurgeArgs := '--purge --keep-data';
    Result := True;
    Exit;
  end;
  Answer := MsgBox(ExpandConstant('{cm:PurgeQuestion}'),
    mbConfirmation, MB_YESNOCANCEL);
  if Answer = IDCANCEL then
  begin
    Result := False;   // kaldirmayi iptal et
    Exit;
  end;
  Result := True;
  if Answer = IDYES then
    PurgeArgs := '--purge'
  else
    PurgeArgs := '--purge --keep-data';
end;

// [UninstallDelete] emniyet kemeri yalniz "tam kaldirma" secildiginde calissin.
function WantFullPurge(): Boolean;
begin
  Result := (PurgeArgs = '--purge');
end;

// Program dosyalari SILINMEDEN once purge'u calistir: tum yol mantigini EXE
// bildigi icin kalintisiz temizlik yalniz boyle garanti edilir. Uzun suren
// adimlar oncesi DURUM ETIKETI guncellenir ("donuyor" izlenimi olmaz).
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ResultCode: Integer;
  ExePath: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    // Once calisan tray uygulamasini ZORLA sonlandir (kaldirma sirasinda exe/
    // veri kilitli kalmasin); ardindan purge (tum yol mantigi) calisir.
    UninstallProgressForm.StatusLabel.Caption :=
      ExpandConstant('{cm:UninstallClosing}');
    UninstallProgressForm.Update;
    ForceKillRunningApp();
    // Purge'u launcher uygular (gomulu backend'i cikartip calistirir).
    ExePath := ExpandConstant('{app}\{#AppExe}');
    if FileExists(ExePath) then
    begin
      UninstallProgressForm.StatusLabel.Caption :=
        ExpandConstant('{cm:UninstallPurging}');
      UninstallProgressForm.Update;
      if (not Exec(ExePath, PurgeArgs, '', SW_HIDE,
          ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
        RaiseException('MCP-CORE veri temizligi tamamlanamadi. ' +
          'Ayrinti: %TEMP%\mcp-core-purge.log');
    end;
  end;
end;
