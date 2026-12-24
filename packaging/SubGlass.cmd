@rem Opens SubGlass, or answers a command in this terminal, for example: SubGlass.cmd --help
@if "%~1"=="" (start "" "%~dp0_internal\pythonw.exe" -m subglass) else "%~dp0_internal\python.exe" -m subglass %*
