; Installateur de Shinri Addon Manager (NSIS 3, encodage UTF-8).
;
;   makensis -DVERSION=1.5.0 -DSRC=..\dist\ShinriAddonManager -DOUTFILE=..\dist\ShinriAddonManager-Setup.exe ShinriAddonManager.nsi
;
; Installation pour le compte Windows courant uniquement : aucun droit administrateur.

Unicode true
SetCompressor /SOLID lzma
RequestExecutionLevel user
ManifestDPIAware true
ManifestSupportedOS all

!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"

!define APP "Shinri Addon Manager"
!define ID "ShinriAddonManager"
!define EXE "ShinriAddonManager.exe"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${ID}"
!define PACK_EXT ".shinripack"
!define PACK_TYPE "${ID}.Pack"

Name "${APP}"
Caption "$(Caption)"
UninstallCaption "$(UnCaption)"
BrandingText "${APP} ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\${ID}"

VIProductVersion "${VERSION}.0"
!macro VersionKeys lang description copyright
  VIAddVersionKey /LANG=${lang} "ProductName" "${APP}"
  VIAddVersionKey /LANG=${lang} "FileDescription" "${description}"
  VIAddVersionKey /LANG=${lang} "FileVersion" "${VERSION}"
  VIAddVersionKey /LANG=${lang} "ProductVersion" "${VERSION}"
  VIAddVersionKey /LANG=${lang} "LegalCopyright" "${copyright}"
!macroend
!insertmacro VersionKeys 1033 "${APP} installer" "Made by Vildox. Unofficial community tool"
!insertmacro VersionKeys 1036 "Installateur de ${APP}" "Fait par Vildox. Outil communautaire non officiel"
!insertmacro VersionKeys 1049 "Установщик ${APP}" "Автор: Vildox. Неофициальный инструмент сообщества"

!define MUI_ICON "..\assets\icon.ico"
!define MUI_UNICON "..\assets\icon.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "bandeau.bmp"

!define MUI_WELCOMEPAGE_TITLE "$(WelcomeTitle)"
!define MUI_WELCOMEPAGE_TEXT "$(WelcomeText)"
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipIfUpdate
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "$(FinishTitle)"
!define MUI_FINISHPAGE_TEXT "$(FinishText)"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "$(FinishRun)"
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipIfUpdate
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

; Langue de Windows si l'installateur la parle, sinon la première : l'anglais.
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "French"
!insertmacro MUI_LANGUAGE "Russian"

!macro Text name english french russian
  LangString ${name} ${LANG_ENGLISH} "${english}"
  LangString ${name} ${LANG_FRENCH} "${french}"
  LangString ${name} ${LANG_RUSSIAN} "${russian}"
!macroend
!insertmacro Text Caption \
  "Installing ${APP}" \
  "Installation de ${APP}" \
  "Установка ${APP}"
!insertmacro Text UnCaption \
  "Uninstalling ${APP}" \
  "Désinstallation de ${APP}" \
  "Удаление ${APP}"
!insertmacro Text WelcomeTitle \
  "Install ${APP}" \
  "Installer ${APP}" \
  "Установить ${APP}"
!insertmacro Text WelcomeText \
  "Install Workshop addons into Shinri Trial, change its characters, music and images, and share your creations with other players.$\r$\n$\r$\nNo administrator rights are needed. A shortcut will be created on the Desktop.$\r$\n$\r$\nClick Install to begin." \
  "Installez des addons du Workshop dans Shinri Trial, changez ses personnages, ses musiques et ses images, et partagez vos créations avec les autres joueurs.$\r$\n$\r$\nAucun droit administrateur n'est nécessaire. Un raccourci sera créé sur le Bureau.$\r$\n$\r$\nCliquez sur Installer pour commencer." \
  "Устанавливайте аддоны Мастерской в Shinri Trial, меняйте персонажей, музыку и изображения игры и делитесь своими работами с другими игроками.$\r$\n$\r$\nПрава администратора не нужны. На рабочем столе появится ярлык.$\r$\n$\r$\nНажмите «Установить», чтобы начать."
!insertmacro Text FinishTitle \
  "Installed!" \
  "C'est installé !" \
  "Готово!"
!insertmacro Text FinishText \
  "You will find ${APP} on the Desktop and in the Start menu." \
  "Vous retrouverez ${APP} sur le Bureau et dans le menu Démarrer." \
  "${APP} теперь на рабочем столе и в меню «Пуск»."
!insertmacro Text FinishRun \
  "Start ${APP} now" \
  "Lancer ${APP} maintenant" \
  "Запустить ${APP} сейчас"
!insertmacro Text CloseFirst \
  "${APP} is running.$\r$\n$\r$\nClose it, then click Retry." \
  "${APP} est ouvert.$\r$\n$\r$\nFermez-le, puis cliquez sur Réessayer." \
  "${APP} запущен.$\r$\n$\r$\nЗакройте его и нажмите «Повторить»."
!insertmacro Text StillOpen \
  "Cancelled: ${APP} is still running." \
  "Annulé : ${APP} est encore ouvert." \
  "Отменено: ${APP} всё ещё запущен."
!insertmacro Text Failed \
  "The installation failed: check your disk space and your antivirus, then try again." \
  "L'installation a échoué : vérifiez l'espace disque et votre antivirus, puis réessayez." \
  "Не удалось установить: проверьте место на диске и антивирус, затем попробуйте ещё раз."
!insertmacro Text PackType \
  "${APP} pack" \
  "Pack ${APP}" \
  "Пак ${APP}"
!insertmacro Text EraseToo \
  "Also erase the settings, the list of addons installed by the software, the changes you turned off and the state from before your packs?$\r$\n$\r$\nThe addons and replacements in Shinri Trial stay in place in any case." \
  "Effacer aussi les réglages, la liste des addons installés par le logiciel, vos modifications désactivées et l'état d'avant vos packs ?$\r$\n$\r$\nLes addons et les remplacements présents dans Shinri Trial restent en place dans tous les cas." \
  "Стереть также настройки, список установленных программой аддонов, выключенные изменения и состояние до ваших паков?$\r$\n$\r$\nАддоны и замены в Shinri Trial в любом случае останутся на месте."

; « /MAJ=1.5.0 » : lancé par le logiciel lui-même, qui se ferme et veut être mis à jour puis relancé. L'argument est la
; version remplacée. Il n'y a alors ni page d'accueil ni page de fin : seule la progression s'affiche.
Var Update
Var Parts
Var Tries

Function .onInit
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/MAJ=" $Update
  IfErrors 0 +2
    StrCpy $Update ""
  ClearErrors
  StrCmp $Update "" +2
    SetAutoClose true
FunctionEnd

Function SkipIfUpdate
  StrCmp $Update "" +2
    Abort
FunctionEnd

; Un programme ouvert ne peut pas être remplacé : on demande de le fermer plutôt que d'échouer à moitié.
; Pendant une mise à jour, on lui laisse d'abord une minute pour se fermer tout seul.
!macro WaitForClose un
Function ${un}WaitForClose
  StrCpy $Tries 0
  retry:
    IfFileExists "$INSTDIR\${EXE}" 0 done
    ClearErrors
    FileOpen $0 "$INSTDIR\${EXE}" a
    IfErrors 0 closed
    StrCmp $Update "" ask
    IntOp $Tries $Tries + 1
    Sleep 250
    IntCmp $Tries 240 ask retry ask
  ask:
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(CloseFirst)" /SD IDCANCEL IDRETRY retry
    Abort "$(StillOpen)"
  closed:
    FileClose $0
  done:
FunctionEnd
!macroend
!insertmacro WaitForClose ""
!insertmacro WaitForClose "un."

; Renomme, en insistant quelques secondes : un antivirus garde parfois un fichier ouvert un instant.
!macro PatientRename from to
  StrCpy $Tries 0
  ${Do}
    ClearErrors
    Rename "${from}" "${to}"
    ${IfNot} ${Errors}
      ${ExitDo}
    ${EndIf}
    IntOp $Tries $Tries + 1
    Sleep 250
    SetErrors
  ${LoopUntil} $Tries >= 40
!macroend

Function Relaunch ; $1 : ce que le logiciel doit annoncer
  StrCmp $Update "" +2
    Exec '"$INSTDIR\${EXE}" $1'
FunctionEnd

; L'Explorateur relit les icônes et les types de fichiers connus.
!macro RefreshIcons
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
!macroend

Section "Programme"
  Call WaitForClose
  ; La nouvelle version est d'abord écrite à part. L'ancienne n'est touchée qu'une fois tout copié : si le disque est plein
  ; ou si l'ordinateur s'éteint, elle fonctionne toujours.
  StrCpy $Parts "$INSTDIR\maj_en_cours"
  RMDir /r "$Parts"
  ClearErrors
  SetOutPath "$Parts"
  File "${SRC}\${EXE}"
  SetOutPath "$Parts\_internal"
  File /r "${SRC}\_internal\*.*"
  SetOutPath "$INSTDIR"
  IfErrors failed

  RMDir /r "$INSTDIR\_internal.ancien"
  Delete "$INSTDIR\${EXE}.ancien"
  ${If} ${FileExists} "$INSTDIR\_internal\*.*"
    !insertmacro PatientRename "$INSTDIR\_internal" "$INSTDIR\_internal.ancien"
    IfErrors failed
  ${EndIf}
  ${If} ${FileExists} "$INSTDIR\${EXE}"
    !insertmacro PatientRename "$INSTDIR\${EXE}" "$INSTDIR\${EXE}.ancien"
    IfErrors restore
  ${EndIf}
  !insertmacro PatientRename "$Parts\_internal" "$INSTDIR\_internal"
  IfErrors restore
  !insertmacro PatientRename "$Parts\${EXE}" "$INSTDIR\${EXE}"
  IfErrors restore
  RMDir /r "$INSTDIR\_internal.ancien"
  Delete "$INSTDIR\${EXE}.ancien"
  RMDir /r "$Parts"
  Goto installed

  restore:
    ${If} ${FileExists} "$INSTDIR\_internal.ancien\*.*"
      RMDir /r "$INSTDIR\_internal"
      Rename "$INSTDIR\_internal.ancien" "$INSTDIR\_internal"
    ${EndIf}
    ${If} ${FileExists} "$INSTDIR\${EXE}.ancien"
      Delete "$INSTDIR\${EXE}"
      Rename "$INSTDIR\${EXE}.ancien" "$INSTDIR\${EXE}"
    ${EndIf}
  failed:
    RMDir /r "$Parts"
    ${If} $Update != ""
    ${AndIf} ${FileExists} "$INSTDIR\${EXE}"
      StrCpy $1 "--maj-echouee"
      Call Relaunch
      Quit
    ${EndIf}
    Abort "$(Failed)"

  installed:
  WriteUninstaller "$INSTDIR\Desinstaller.exe"
  ${If} $Update == "" ; une mise à jour ne recrée pas un raccourci que le joueur a retiré
    CreateShortcut "$DESKTOP\${APP}.lnk" "$INSTDIR\${EXE}"
    CreateShortcut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\${EXE}"
  ${EndIf}

  ; Un double-clic sur un pack reçu d'un ami l'ouvre dans le logiciel
  WriteRegStr HKCU "Software\Classes\${PACK_EXT}" "" "${PACK_TYPE}"
  WriteRegStr HKCU "Software\Classes\${PACK_TYPE}" "" "$(PackType)"
  WriteRegStr HKCU "Software\Classes\${PACK_TYPE}\DefaultIcon" "" "$INSTDIR\${EXE},0"
  WriteRegStr HKCU "Software\Classes\${PACK_TYPE}\shell\open\command" "" '"$INSTDIR\${EXE}" "%1"'
  !insertmacro RefreshIcons

  ; Entrée dans Paramètres Windows > Applications
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "Vildox"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Desinstaller.exe"'
  WriteRegStr HKCU "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Desinstaller.exe" /S'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  WriteRegDWORD HKCU "${UNINST_KEY}" "EstimatedSize" $0
SectionEnd

Function .onInstSuccess
  StrCpy $1 "--apres-maj $Update"
  Call Relaunch
FunctionEnd

Section "Uninstall"
  Call un.WaitForClose
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\maj_en_cours"
  Delete "$INSTDIR\${EXE}"
  Delete "$INSTDIR\Desinstaller.exe"
  RMDir "$INSTDIR" ; seulement s'il est vide
  Delete "$DESKTOP\${APP}.lnk"
  Delete "$SMPROGRAMS\${APP}.lnk"
  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "Software\Classes\${PACK_TYPE}"
  ReadRegStr $0 HKCU "Software\Classes\${PACK_EXT}" ""
  ${If} $0 == "${PACK_TYPE}" ; sinon, un autre logiciel a repris ce type de fichier
    DeleteRegKey HKCU "Software\Classes\${PACK_EXT}"
  ${EndIf}
  !insertmacro RefreshIcons

  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "$(EraseToo)" /SD IDNO IDNO keep
    ; Uniquement nos fichiers. Restent : « recovered », qui peut contenir d'anciennes versions mises à l'abri, et « auteur.json »,
    ; la clé sans laquelle un joueur ne pourrait plus modifier ni retirer ce qu'il a publié.
    Delete "$LOCALAPPDATA\${ID}\settings.json"
    Delete "$LOCALAPPDATA\${ID}\installed.json"
    Delete "$LOCALAPPDATA\${ID}\app.lock"
    Delete "$LOCALAPPDATA\${ID}\steam_pages.json"
    Delete "$LOCALAPPDATA\${ID}\ambiance.json"
    Delete "$LOCALAPPDATA\${ID}\bibliotheque.json"
    RMDir /r "$LOCALAPPDATA\${ID}\manifests"
    RMDir /r "$LOCALAPPDATA\${ID}\logs"
    RMDir /r "$LOCALAPPDATA\${ID}\apercus"
    RMDir /r "$LOCALAPPDATA\${ID}\maj"
    RMDir /r "$LOCALAPPDATA\${ID}\images"
    RMDir /r "$LOCALAPPDATA\${ID}\reserve"
    RMDir /r "$LOCALAPPDATA\${ID}\corbeille"
    RMDir /r "$LOCALAPPDATA\${ID}\packs"
    RMDir /r "$LOCALAPPDATA\${ID}\packs_travail"
    RMDir /r "$LOCALAPPDATA\${ID}\detourage"
    RMDir "$LOCALAPPDATA\${ID}"
  keep:
SectionEnd
