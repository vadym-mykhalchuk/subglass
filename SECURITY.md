# Security

## What SubGlass does on your computer

| | |
| :--- | :--- |
| Sound | Listens to what the computer plays, never to the microphone. Audio stays in memory and is not saved |
| Text | Recognised and translated locally. Written to the log only if you set `log_transcripts = true` |
| Network | Downloads the models once, from huggingface.co and raw.githubusercontent.com. With a cloud translator that you set up yourself, finished sentences also go to that service. `offline_mode = true` switches off both |
| Telemetry | None. The statistics built into ONNX Runtime, one of the libraries, are switched off |
| Rights | Installs for your account only and does not ask for administrator rights |
| Autostart, services, background updates | None |
| Keyboard | Asks Windows for three shortcuts. It does not see what you type in other programs |
| Files | The program is in `%LOCALAPPDATA%\Programs\SubGlass`, settings, logs, and models are in `%LOCALAPPDATA%\SubGlass` |
| Registry | One entry in the list of installed programs |

Uninstalling removes the program, its shortcuts, and the registry entry. Settings and models stay for the next
installation. To remove them too, delete `%LOCALAPPDATA%\SubGlass`.

## Check a download

Releases are built by [GitHub Actions](.github/workflows/release.yml) from the code in this repository. Since 0.2.1
every file has a signed record of that, which the [GitHub CLI](https://cli.github.com/) can check:

```powershell
gh attestation verify SubGlass-Setup.exe --repo vadym-mykhalchuk/subglass
```

Without the GitHub CLI, compare the output of this command with `SHA256SUMS.txt` on the release page:

```powershell
Get-FileHash SubGlass-Setup.exe
```

## Windows or an antivirus shows a warning

The installer has no code signing certificate, so Windows SmartScreen says that the publisher is unknown. Some
antiviruses also distrust programs packed with PyInstaller, because malware uses the same packer. Check the file as
described above. If the check fails, delete the file. If it passes and your antivirus still objects, please
[open an issue](https://github.com/vadym-mykhalchuk/subglass/issues) with the names of the antivirus and of the threat.

## How the project protects you

- Every model is pinned to one version, and its size and SHA-256 are checked before it is used.
- The libraries in a release are the ones in `uv.lock`, checked by hash. Build steps are pinned to exact commits.
- API keys are kept in Windows Credential Manager, are removed from logs, and are sent only over HTTPS or to
  your own computer.
- Speech, translations, and glossary definitions are shown as plain text, so they cannot load pictures or links.
- A glossary pack cannot run code, but it contains regular expressions, and a bad one can freeze the translation.
  Use packs from people you trust.

## Report a vulnerability

Please do not describe it in public. [Open an issue](https://github.com/vadym-mykhalchuk/subglass/issues/new) that says
only that you found a security problem, and you will get a private way to send the details. Fixes go into the latest
release only.
