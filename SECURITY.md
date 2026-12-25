# Security

## What SubGlass does on your computer

| | |
| :--- | :--- |
| Sound | Listens to what the computer plays, never to the microphone. Audio stays in memory and is not saved |
| Text | Recognised and translated locally. Written to the log only if you set `log_transcripts = true` |
| Network | Downloads the models once, from huggingface.co and raw.githubusercontent.com. With a cloud translator that you set up yourself, finished sentences also go to that service. `offline_mode = true` switches off both |
| Telemetry | None. The statistics built into ONNX Runtime, one of the libraries, are switched off |
| Programs | Runs in the official `pythonw.exe`, signed by the Python Software Foundation. Task Manager calls it Python |
| Rights | Installs for your account only and does not ask for administrator rights |
| Autostart, services, background updates | None |
| Keyboard | Asks Windows for three shortcuts. It does not see what you type in other programs |
| Files | The default program folder is `%LOCALAPPDATA%\Programs\SubGlass`. Settings, logs and models are in `%LOCALAPPDATA%\SubGlass` |
| Registry | One entry in the list of installed programs |

From 0.4.2, choose a new or empty folder that only you and trusted users can modify.
You can select either shortcut, both,
or neither. The desktop shortcut and opening the app on completion are off by default on a new
installation. An update uses the existing shortcuts as defaults.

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

## Code signing policy

SubGlass plans to use SignPath Foundation for code signing. Until the project is accepted, the installer is not
signed. After that, this applies:

> Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org)

- Committer, reviewer and approver: [Vadym Mykhalchuk](https://github.com/vadym-mykhalchuk). Changes from anyone else
  are reviewed before they are merged, and every signature is approved by hand.
- Only the installer that GitHub Actions builds from this repository is signed.
- Privacy: this program will not transfer any information to other networked systems unless specifically requested by
  the user or the person installing or operating it. Downloading the models uses
  [Hugging Face](https://huggingface.co/privacy) and
  [GitHub](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement). If you set up a
  cloud translator, the text goes to [DeepL](https://www.deepl.com/privacy) or
  [OpenAI](https://openai.com/policies/privacy-policy/).

## Windows or an antivirus shows a warning

The installer has no Windows code signing certificate. A GitHub attestation verifies build
provenance. A matching SHA-256 identifies the exact file. Neither check determines whether it is safe.

If an antivirus flags a download, leave protection enabled and wait to run the file until the warning
is understood. Compare the hash with that release and look up that exact hash in VirusTotal.
Reports for other versions or local builds can differ. Please
[open an issue](https://github.com/vadym-mykhalchuk/subglass/issues) with the version, file name,
SHA-256, antivirus and detection name. Omit personal paths, logs and API keys.

## How the project protects you

- Every model is pinned to one version, and its size and SHA-256 are checked before it is used.
- The libraries in a release are the ones in `uv.lock`, checked by hash. Build steps are pinned to exact commits.
- SubGlass loads its credential library when you use a cloud translator. It reads its own key for
  that provider from Windows Credential Manager. An OpenAI-compatible service receives the configured
  key and text, so only set `OPENAI_BASE_URL` to an endpoint you trust. Remote endpoints must use HTTPS.
- Speech, translations, and glossary definitions are shown as plain text, so they cannot load pictures or links.
- A glossary pack cannot run code, but it contains regular expressions, and a bad one can freeze the translation.
  Use packs from people you trust.

## Report a vulnerability

Please do not describe it in public. [Open an issue](https://github.com/vadym-mykhalchuk/subglass/issues/new) that says
only that you found a security problem, and you will get a private way to send the details. Fixes go into the latest
release only.
