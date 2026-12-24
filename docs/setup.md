# Setup details

The [README](../README.md) covers a normal installation. This page has the rest.

## Folder and shortcuts

The installer suggests `%LOCALAPPDATA%\Programs\SubGlass`. You can pick another new or empty folder that
you can write to, such as `D:\Apps\SubGlass`. An update always goes to the folder you already use.

A new installation adds only the Start menu shortcut unless you tick the desktop one. An update keeps the
shortcuts you still have, and unticking one removes it. Without shortcuts, open `SubGlass.cmd` in the
program folder.

Before an update, close SubGlass with **Quit** in the panel or in the tray menu.

## Move to another drive

1. Close SubGlass and uninstall it.
2. Install it again and choose the new folder.

Settings and models stay in `%LOCALAPPDATA%\SubGlass`, so nothing is downloaded twice. They stay there after
uninstalling too. Delete that folder if you no longer need them.

## Silent installation

```powershell
Start-Process .\SubGlass-Setup.exe -ArgumentList '/S' -Wait
```

| Switch | Effect |
| :--- | :--- |
| `/S` | No windows. SubGlass is not started afterwards |
| `/DESKTOP`, `/NODESKTOP` | With or without the desktop shortcut |
| `/STARTMENU`, `/NOSTARTMENU` | With or without the Start menu shortcut |
| `/NOINTEGRATION` | No shortcuts and no entry in the list of installed programs, for a separate copy in its own folder |

## Portable version

Download the `cpu` or `cuda12` archive from the
[latest release](https://github.com/vadym-mykhalchuk/subglass/releases/latest), extract all of it and open
`SubGlass.cmd`. The `cuda12` archive is for NVIDIA cards and is about 1.4 GB.

`SubGlass.cmd` also answers commands in a terminal. `SubGlass.cmd --help` lists them, and
`SubGlass.cmd doctor` checks that the program is complete.

## Shortcuts that are already taken

If another program uses a default shortcut, SubGlass tries `Ctrl+Alt+Shift` and then `Win+Alt+Shift` with the
same letter. The panel and the tray menu show the ones in use. The buttons work even if none is free.

## Cloud translation

SubGlass translates on your computer. To use DeepL instead, run this in a copy of the source code, which
stores your key in Windows Credential Manager:

```powershell
uv run keyring set SubGlass deepl_api_key
```

Then set `mt_provider = "cloud_deepl"` under `[translation]` in `%LOCALAPPDATA%\SubGlass\config.toml`.

For a service compatible with OpenAI, store `openai_api_key` and choose `cloud_openai`. Set `OPENAI_BASE_URL`
and `SUBGLASS_OPENAI_MODEL` if you need them.

A cloud translator receives the text of finished sentences. `offline_mode = true` under `[runtime]` keeps
everything on your computer and needs the models downloaded beforehand.
