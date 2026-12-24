Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"
!include "nsDialogs.nsh"
!include "Win\COM.nsh"
!define ENTRY "Software\Microsoft\Windows\CurrentVersion\Uninstall\SubGlass"
!define APP "$INSTDIR\SubGlassDesktop.exe"
!define MENU_LINK "$SMPROGRAMS\SubGlass.lnk"
!define DESKTOP_LINK "$DESKTOP\SubGlass.lnk"

Var NoIntegration
Var MenuShortcut
Var DesktopShortcut
Var MenuCheck
Var DesktopCheck

Name "SubGlass"
OutFile "..\dist\SubGlass-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\SubGlass"
RequestExecutionLevel user
ManifestDPIAware true
SetCompressor /SOLID lzma
SetCompressorDictSize 16
ShowInstDetails hide
BrandingText "SubGlass  ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "SubGlass"
VIAddVersionKey "CompanyName" "Vadym Mykhalchuk"
VIAddVersionKey "FileDescription" "SubGlass Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "OriginalFilename" "SubGlass-Setup.exe"
VIAddVersionKey "LegalCopyright" "Copyright 2026 Vadym Mykhalchuk"
!define MUI_ICON "..\assets\icons\subglass_tray.ico"
!define MUI_UNICON "..\assets\icons\subglass_tray.ico"
!define MUI_INSTFILESPAGE_COLORS "11141E EFEFFC"
Page custom ShowOptions SaveOptions
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "${APP}"
!define MUI_FINISHPAGE_RUN_NOTCHECKED
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipStandalonePage
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Ukrainian"
!insertmacro MUI_LANGUAGE "Russian"

LangString OptionsTitle ${LANG_ENGLISH} "Install SubGlass ${VERSION}"
LangString OptionsTitle ${LANG_UKRAINIAN} "Встановлення SubGlass ${VERSION}"
LangString OptionsTitle ${LANG_RUSSIAN} "Установка SubGlass ${VERSION}"
LangString OptionsSubtitle ${LANG_ENGLISH} "Only your Windows account will use this installation."
LangString OptionsSubtitle ${LANG_UKRAINIAN} "Програма буде доступна лише для вашого облікового запису Windows."
LangString OptionsSubtitle ${LANG_RUSSIAN} "Программа будет доступна только для вашей учётной записи Windows."
LangString FolderLabel ${LANG_ENGLISH} "Installation folder"
LangString FolderLabel ${LANG_UKRAINIAN} "Папка встановлення"
LangString FolderLabel ${LANG_RUSSIAN} "Папка установки"
LangString LinksLabel ${LANG_ENGLISH} "Shortcuts"
LangString LinksLabel ${LANG_UKRAINIAN} "Ярлики"
LangString LinksLabel ${LANG_RUSSIAN} "Ярлыки"
LangString InMenu ${LANG_ENGLISH} "In the Start menu"
LangString InMenu ${LANG_UKRAINIAN} "У меню «Пуск»"
LangString InMenu ${LANG_RUSSIAN} "В меню «Пуск»"
LangString OnDesktop ${LANG_ENGLISH} "On the desktop"
LangString OnDesktop ${LANG_UKRAINIAN} "На робочому столі"
LangString OnDesktop ${LANG_RUSSIAN} "На рабочем столе"
LangString ModelNote ${LANG_ENGLISH} "Your settings and models are kept when you update. SubGlass downloads any missing models when you start captions."
LangString ModelNote ${LANG_UKRAINIAN} "Під час оновлення налаштування й моделі зберігаються. SubGlass завантажить відсутні моделі, коли ви ввімкнете субтитри."
LangString ModelNote ${LANG_RUSSIAN} "При обновлении настройки и модели сохраняются. SubGlass загрузит недостающие модели, когда вы включите субтитры."

; Never overwrite or delete an unrelated file named SubGlass.lnk. Read the
; stored target without resolving it, including during uninstallation.
!macro ReadLinkTarget prefix
Function ${prefix}ReadLinkTarget
    Exch $0
    Push $1
    Push $2
    Push $3
    StrCpy $3 ""
    !insertmacro ComHlpr_CreateInProcInstance ${CLSID_ShellLink} ${IID_IShellLink} r1 ""
    ${If} $1 P<> 0
        ${IUnknown::QueryInterface} $1 '("${IID_IPersistFile}",.r2)'
        ${If} $2 P<> 0
            ${IPersistFile::Load} $2 '(r0,${STGM_READ}).r0'
            ${If} $0 = 0
                ${IShellLink::GetPath} $1 '(.r3,${NSIS_MAX_STRLEN},0,4)'
            ${EndIf}
            ${IUnknown::Release} $2 ""
        ${EndIf}
        ${IUnknown::Release} $1 ""
    ${EndIf}
    StrCpy $0 $3
    Pop $3
    Pop $2
    Pop $1
    Exch $0
FunctionEnd
!macroend
!insertmacro ReadLinkTarget ""
!insertmacro ReadLinkTarget "un."

; A shortcut deleted by the user must stay deleted on the next update.
!macro ShortcutChoice path state initial enable disable
    StrCpy ${state} ${initial}
    ${If} ${FileExists} "$INSTDIR\SubGlassDesktop.exe"
        StrCpy ${state} ${BST_UNCHECKED}
    ${EndIf}
    ${If} ${FileExists} "${path}"
        Push "${path}"
        Call ReadLinkTarget
        Pop $1
        ${If} $1 == "${APP}"
            StrCpy ${state} ${BST_CHECKED}
        ${Else}
            StrCpy ${state} -1
        ${EndIf}
    ${EndIf}
    ${If} ${state} != -1
        ClearErrors
        ${GetOptions} $0 "${enable}" $1
        IfErrors +2
        StrCpy ${state} ${BST_CHECKED}
        ClearErrors
        ${GetOptions} $0 "${disable}" $1
        IfErrors +2
        StrCpy ${state} ${BST_UNCHECKED}
    ${EndIf}
!macroend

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
    ${GetParameters} $0
    ClearErrors
    ${GetOptions} $0 "/NOINTEGRATION" $1
    ${IfNot} ${Errors}
        StrCpy $NoIntegration 1
        Return
    ${EndIf}
    !insertmacro ShortcutChoice "${MENU_LINK}" $MenuShortcut ${BST_CHECKED} "/STARTMENU" "/NOSTARTMENU"
    !insertmacro ShortcutChoice "${DESKTOP_LINK}" $DesktopShortcut ${BST_UNCHECKED} "/DESKTOP" "/NODESKTOP"
    ClearErrors
FunctionEnd

Function SkipStandalonePage
    ${If} $NoIntegration == 1
        Abort
    ${EndIf}
FunctionEnd

Function ShowOptions
    Call SkipStandalonePage
    !insertmacro MUI_HEADER_TEXT "$(OptionsTitle)" "$(OptionsSubtitle)"
    nsDialogs::Create 1018
    Pop $0
    ${If} $0 == error
        SetErrorLevel 1
        Quit
    ${EndIf}
    ${NSD_CreateLabel} 0 2u 100% 10u "$(FolderLabel)"
    Pop $0
    ${NSD_CreateText} 0 16u 100% 14u "$INSTDIR"
    Pop $0
    SendMessage $0 ${EM_SETREADONLY} 1 0
    ${NSD_CreateLabel} 0 44u 100% 10u "$(LinksLabel)"
    Pop $0
    ${NSD_CreateCheckbox} 0 59u 100% 12u "$(InMenu)"
    Pop $MenuCheck
    ${NSD_CreateCheckbox} 0 76u 100% 12u "$(OnDesktop)"
    Pop $DesktopCheck
    ${If} $MenuShortcut == -1
        EnableWindow $MenuCheck 0
    ${Else}
        ${NSD_SetState} $MenuCheck $MenuShortcut
    ${EndIf}
    ${If} $DesktopShortcut == -1
        EnableWindow $DesktopCheck 0
    ${Else}
        ${NSD_SetState} $DesktopCheck $DesktopShortcut
    ${EndIf}
    ${NSD_CreateLabel} 0 105u 100% 32u "$(ModelNote)"
    Pop $0
    nsDialogs::Show
FunctionEnd

Function SaveOptions
    ${NSD_GetState} $MenuCheck $MenuShortcut
    ${NSD_GetState} $DesktopCheck $DesktopShortcut
FunctionEnd

!macro ApplyShortcut prefix path state
    ${If} ${FileExists} "${path}"
        Push "${path}"
        Call ${prefix}ReadLinkTarget
        Pop $1
        ${If} $1 == "${APP}"
        ${AndIf} ${state} == ${BST_UNCHECKED}
            Delete "${path}"
        ${EndIf}
    ${ElseIf} ${state} == ${BST_CHECKED}
        CreateShortcut "${path}" "${APP}"
    ${EndIf}
!macroend

Section "SubGlass"
    ; Libraries of an older version would stay behind, with their old holes.
    RMDir /r "$INSTDIR\_internal"
    SetOutPath "$INSTDIR"
    File /r "..\dist\subglass\*.*"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    ${If} $NoIntegration == 1
        FileOpen $2 "$INSTDIR\no-integration.flag" w
        FileClose $2
        Return
    ${EndIf}
    Delete "$INSTDIR\no-integration.flag"
    !insertmacro ApplyShortcut "" "${MENU_LINK}" $MenuShortcut
    !insertmacro ApplyShortcut "" "${DESKTOP_LINK}" $DesktopShortcut
    WriteRegStr HKCU "${ENTRY}" "DisplayName" "SubGlass"
    WriteRegStr HKCU "${ENTRY}" "DisplayVersion" "${VERSION}"
    WriteRegStr HKCU "${ENTRY}" "DisplayIcon" "$INSTDIR\SubGlassDesktop.exe"
    WriteRegStr HKCU "${ENTRY}" "Publisher" "Vadym Mykhalchuk"
    WriteRegStr HKCU "${ENTRY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${ENTRY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegDWORD HKCU "${ENTRY}" "NoModify" 1
    WriteRegDWORD HKCU "${ENTRY}" "NoRepair" 1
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
    !insertmacro ApplyShortcut "un." "${MENU_LINK}" ${BST_UNCHECKED}
    !insertmacro ApplyShortcut "un." "${DESKTOP_LINK}" ${BST_UNCHECKED}
    DeleteRegKey HKCU "${ENTRY}"
    files:
    Delete "$INSTDIR\no-integration.flag"
    RMDir /r "$INSTDIR\_internal"
    Delete "$INSTDIR\subglass.exe"
    Delete "$INSTDIR\SubGlassDesktop.exe"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
SectionEnd
