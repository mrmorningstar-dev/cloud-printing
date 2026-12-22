; Build with build.sh. Install: double-click. Without windows, for many PCs:
;   CloudPrintingSetup.exe /S /SERVER=https://api.example.com
; and then connect with: "C:\Program Files\Cloud Printing\CloudPrinting.exe" setup --console
Unicode true
ManifestDPIAware true
RequestExecutionLevel admin
SetCompressor /SOLID lzma

!include MUI2.nsh
!include FileFunc.nsh
!include LogicLib.nsh
!include x64.nsh
!include WinVer.nsh

!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\CloudPrinting"

Name "Cloud Printing"
OutFile "${OUTPUT}"
InstallDir "$PROGRAMFILES64\Cloud Printing"
BrandingText "Cloud Printing ${VERSION}"

VIProductVersion "${VERSION}.0"
VIAddVersionKey ProductName "Cloud Printing"
VIAddVersionKey FileDescription "Cloud Printing setup"
VIAddVersionKey FileVersion "${VERSION}"
VIAddVersionKey LegalCopyright ""

!define MUI_ABORTWARNING
!define MUI_COMPONENTSPAGE_NODESC
!define MUI_WELCOMEPAGE_TITLE "Connect the printers of this PC"
!define MUI_WELCOMEPAGE_TEXT "You do this only once. Afterwards Cloud Printing works in the background, and you print from the website.$\r$\n$\r$\nHave your account ready. At the end you get a code to approve on the website."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Var Server

Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "Cloud Printing needs 64-bit Windows 10 or later." /SD IDOK
    Abort
  ${EndIf}
  SetRegView 64
  SetShellVarContext all
  ${GetParameters} $0
  ${GetOptions} $0 "/SERVER=" $Server
  ${If} $Server == ""
    StrCpy $Server "${SERVER}"
  ${EndIf}
FunctionEnd

Function un.onInit
  SetRegView 64
  SetShellVarContext all
FunctionEnd

; Runs a Windows command that must succeed.
!macro Must COMMAND WHAT
  nsExec::ExecToLog '${COMMAND}'
  Pop $0
  ${If} $0 != 0
    DetailPrint "${WHAT} failed (code $0)."
    MessageBox MB_ICONSTOP "${WHAT} failed (code $0). Setup cannot continue." /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
!macroend

Section "Cloud Printing" SecMain
  SectionIn RO

  ; An update replaces the files, so the service has to let go of them first.
  nsExec::ExecToLog '"$SYSDIR\net.exe" stop CloudPrinting'
  Pop $0

  ; The process can live a moment longer than the service.
  ${For} $1 1 60
    ClearErrors
    Delete "$INSTDIR\CloudPrinting.exe"
    ${IfNot} ${Errors}
      ${Break}
    ${EndIf}
    Sleep 500
  ${Next}
  ${If} ${FileExists} "$INSTDIR\CloudPrinting.exe"
    MessageBox MB_ICONSTOP "The running program could not be replaced. Restart the PC and run setup again." /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}

  SetOutPath "$INSTDIR"
  File "${FILES}\CloudPrinting.exe"
  File "${FILES}\pdfium.dll"
  File "${FILES}\THIRD-PARTY.txt"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  nsExec::ExecToLog '"$SYSDIR\sc.exe" query CloudPrinting'
  Pop $0
  ${If} $0 != 0
    ; An account of its own, with no rights except its own folder and printing.
    !insertmacro Must '"$SYSDIR\sc.exe" create CloudPrinting binPath= "\"$INSTDIR\CloudPrinting.exe\" service" start= auto obj= "NT SERVICE\CloudPrinting" DisplayName= "Cloud Printing"' "Adding the background service"
  ${EndIf}
  nsExec::ExecToLog '"$SYSDIR\sc.exe" description CloudPrinting "Prints the documents that you send from the Cloud Printing website."'
  Pop $0
  ; Start again after a crash: after 5 seconds, 30 seconds, and then every minute.
  nsExec::ExecToLog '"$SYSDIR\sc.exe" failure CloudPrinting reset= 86400 actions= restart/5000/restart/30000/restart/60000'
  Pop $0

  ReadEnvStr $1 ProgramData
  CreateDirectory "$1\CloudPrinting"
  !insertmacro Must '"$SYSDIR\icacls.exe" "$1\CloudPrinting" /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "NT SERVICE\CloudPrinting:(OI)(CI)M"' "Protecting the data folder"

  CreateShortcut "$SMPROGRAMS\Cloud Printing setup.lnk" "$INSTDIR\CloudPrinting.exe" "setup"

  WriteRegStr HKLM "${UNINSTALL_KEY}" DisplayName "Cloud Printing"
  WriteRegStr HKLM "${UNINSTALL_KEY}" DisplayVersion "${VERSION}"
  WriteRegStr HKLM "${UNINSTALL_KEY}" DisplayIcon "$INSTDIR\CloudPrinting.exe"
  WriteRegStr HKLM "${UNINSTALL_KEY}" UninstallString '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKLM "${UNINSTALL_KEY}" QuietUninstallString '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKLM "${UNINSTALL_KEY}" NoModify 1
  WriteRegDWORD HKLM "${UNINSTALL_KEY}" NoRepair 1
SectionEnd

Section "Keep this PC awake while it is plugged in" SecAwake
  ; A sleeping PC cannot print.
  nsExec::ExecToLog '"$SYSDIR\powercfg.exe" /change standby-timeout-ac 0'
  Pop $0
  nsExec::ExecToLog '"$SYSDIR\powercfg.exe" /change hibernate-timeout-ac 0'
  Pop $0
SectionEnd

Section "-Connect"
  ${IfNot} ${Silent}
    DetailPrint "Connecting this PC to your account..."
    ${If} $Server == ""
      ExecWait '"$INSTDIR\CloudPrinting.exe" setup' $0
    ${Else}
      ExecWait '"$INSTDIR\CloudPrinting.exe" setup --server "$Server"' $0
    ${EndIf}
    ${If} $0 != 0
      MessageBox MB_ICONINFORMATION "This PC is not connected yet. Open $\"Cloud Printing setup$\" in the Start menu to try again."
    ${EndIf}
  ${EndIf}
SectionEnd

Section "Uninstall"
  nsExec::ExecToLog '"$SYSDIR\net.exe" stop CloudPrinting'
  Pop $0
  nsExec::ExecToLog '"$SYSDIR\sc.exe" delete CloudPrinting'
  Pop $0
  Delete "$SMPROGRAMS\Cloud Printing setup.lnk"
  Delete "$INSTDIR\CloudPrinting.exe"
  Delete "$INSTDIR\pdfium.dll"
  Delete "$INSTDIR\THIRD-PARTY.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  ; The connection to the account ends here. Logs and job records are not needed any more.
  ReadEnvStr $1 ProgramData
  Delete "$1\CloudPrinting\secret.bin"
  Delete "$1\CloudPrinting\settings.json"
  Delete "$1\CloudPrinting\logs\log-*.txt"
  Delete "$1\CloudPrinting\jobs\*.json"
  RMDir "$1\CloudPrinting\logs"
  RMDir "$1\CloudPrinting\jobs"
  RMDir "$1\CloudPrinting\work"
  RMDir "$1\CloudPrinting"
  DeleteRegKey HKLM "${UNINSTALL_KEY}"
SectionEnd
