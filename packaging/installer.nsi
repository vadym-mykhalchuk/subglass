Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"
!define ENTRY "Software\Microsoft\Windows\CurrentVersion\Uninstall\SubGlass"
Name "SubGlass"
OutFile "..\dist\SubGlass-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\SubGlass"
RequestExecutionLevel user
ManifestDPIAware true
SetCompressor /SOLID lzma
SetCompressorDictSize 16
ShowInstDetails nevershow
AutoCloseWindow true
BrandingText "SubGlass  ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "SubGlass"
VIAddVersionKey "CompanyName" "Vadym Mykhalchuk"
VIAddVersionKey "FileDescription" "SubGlass Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "Copyright 2026 Vadym Mykhalchuk"
!define MUI_ICON "..\assets\icons\subglass_tray.ico"
!define MUI_UNICON "..\assets\icons\subglass_tray.ico"
!define MUI_INSTFILESPAGE_COLORS "11141E EFEFFC"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Ukrainian"
!insertmacro MUI_LANGUAGE "Russian"

Function .onInit
    ${IfNot} ${RunningX64}
        MessageBox MB_ICONSTOP "SubGlass requires 64-bit Windows." /SD IDOK
        Abort
    ${EndIf}
    SetShellVarContext current
    check_running:
    System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "SubGlass.single-instance") p.r0'
    ${If} $0 != 0
        System::Call 'kernel32::CloseHandle(p r0)'
        MessageBox MB_ICONEXCLAMATION|MB_RETRYCANCEL "Exit SubGlass from the tray before updating.$\r$\nЗакрийте SubGlass у треї перед оновленням.$\r$\nЗакройте SubGlass в трее перед обновлением." /SD IDCANCEL IDRETRY check_running
        Abort
    ${EndIf}
FunctionEnd

Section "SubGlass"
    ; Libraries of an older version would stay behind, with their old holes.
    RMDir /r "$INSTDIR\_internal"
    SetOutPath "$INSTDIR"
    File /r "..\dist\subglass\*.*"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    ${GetParameters} $0
    ClearErrors
    ${GetOptions} $0 "/NOINTEGRATION" $1
    IfErrors integrate
    FileOpen $2 "$INSTDIR\no-integration.flag" w
    FileClose $2
    Goto done
    integrate:
    Delete "$INSTDIR\no-integration.flag"
    CreateShortcut "$SMPROGRAMS\SubGlass.lnk" "$INSTDIR\SubGlassDesktop.exe"
    CreateShortcut "$DESKTOP\SubGlass.lnk" "$INSTDIR\SubGlassDesktop.exe"
    WriteRegStr HKCU "${ENTRY}" "DisplayName" "SubGlass"
    WriteRegStr HKCU "${ENTRY}" "DisplayVersion" "${VERSION}"
    WriteRegStr HKCU "${ENTRY}" "DisplayIcon" "$INSTDIR\SubGlassDesktop.exe"
    WriteRegStr HKCU "${ENTRY}" "Publisher" "Vadym Mykhalchuk"
    WriteRegStr HKCU "${ENTRY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${ENTRY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegDWORD HKCU "${ENTRY}" "NoModify" 1
    WriteRegDWORD HKCU "${ENTRY}" "NoRepair" 1
    IfSilent done
    Exec '"$INSTDIR\SubGlassDesktop.exe"'
    done:
SectionEnd

Section "Uninstall"
    SetShellVarContext current
    check_running:
    System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "SubGlass.single-instance") p.r0'
    ${If} $0 != 0
        System::Call 'kernel32::CloseHandle(p r0)'
        MessageBox MB_ICONEXCLAMATION|MB_RETRYCANCEL "Exit SubGlass before uninstalling.$\r$\nЗакрийте SubGlass у треї.$\r$\nЗакройте SubGlass в трее." /SD IDCANCEL IDRETRY check_running
        Abort
    ${EndIf}
    IfFileExists "$INSTDIR\no-integration.flag" files
    Delete "$SMPROGRAMS\SubGlass.lnk"
    Delete "$DESKTOP\SubGlass.lnk"
    DeleteRegKey HKCU "${ENTRY}"
    files:
    Delete "$INSTDIR\no-integration.flag"
    RMDir /r "$INSTDIR\_internal"
    Delete "$INSTDIR\subglass.exe"
    Delete "$INSTDIR\SubGlassDesktop.exe"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
SectionEnd
