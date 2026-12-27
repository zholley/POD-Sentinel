# Platform support

The same Python application serves the dashboard on 127.0.0.1:8765 on both platforms. The browser and server run locally. Keep one instance open and stop it with Ctrl+C before switching builds. No background login agent is installed.

## Desktop notifications

Settings → Preferences → Desktop notifications is on by default. Save all settings to apply changes. A successful manual or scheduled sync groups newly detected urgent issues into one notification with an order count. Repeated syncs skip unchanged alerts, including those detected while notifications were disabled. The first import can notify for existing urgent issues. Windows uses the tray icon and macOS uses the system notification service through osascript. System permissions and Focus settings can suppress delivery. POD Sentinel must be running.

## Windows 10 and 11

The Windows build embeds POD Sentinel as the executable's file description and product name and verifies both before packaging. The version comes from AppVersion in windows.iss. For release testing, launch the installed app and confirm Task Manager shows POD Sentinel on the Processes tab and POD Sentinel.exe on Details. The development shortcut still runs pythonw.exe.

In Settings → Preferences, enable background startup and save all settings to launch at Windows sign-in. This is off by default. It uses the current user's Run entry for POD Sentinel and opens no browser. Only one copy can register at a time. Disable it before moving or removing that copy. The setting is independent of database snapshots and the app's data reset. Windows may delay startup or block it through Startup Apps. The installed Windows app runs without a console. This option is unavailable on macOS.

The Windows launcher displays the shield in the notification area while the server is running. Windows may put it under the hidden icons arrow. Click to reopen the dashboard or right-click to open or exit. The icon indicates that the process is running. Check the dashboard for connection and sync status. The macOS launcher does not add a menu bar icon.

Setup.cmd, Launch.cmd, and the optional desktop shortcut still use the Windows virtual environment. The database and snapshot remain in %LOCALAPPDATA%\POD Sentinel. Existing users can launch normally. The pywin32 dependency was already required.

On first startup, the app checks the user's Generic Credentials entry named POD Sentinel/Printify. When only token.dpapi exists, the app decrypts it under the original Windows account, writes the token to Credential Manager, reads it back and verifies equality before removing the legacy file. An unsuccessful migration retains the encrypted file and displays a warning. If saved entries disagree, the native entry takes precedence. Test and save the intended token in Settings to resolve the conflict. Earlier builds cannot read the new entry and would need a token entered again. The Windows adapter accepts up to 2,560 UTF-8 bytes. No secret is included in the database backup.

## macOS source launch

Use Python 3.12 from a native arm64 environment on Apple Silicon or an x86_64 environment on Intel. Open Terminal in the source directory and run

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python launch.py --self-test
sh Launch.command
```

For Finder launch after setup, run `chmod +x Launch.command` once. Keep Terminal open. The application uses ~/Library/Application Support/POD Sentinel for the SQLite database and snapshot. Enter the token through Settings on each computer. The native macOS Keychain backend may prompt for access. If denied, unlock the login keychain and retry. A changed Python executable or packaged binary can prompt again. There is no plaintext alternative. Local database files and exported reports remain unencrypted on both systems.

Mac compatibility needs real-device testing. No Finder shortcut automation, signed app bundle, notarization, or DMG is supplied. No cross-device synchronization of settings or alert decisions is implemented. Never copy a Windows virtual environment or DPAPI file to macOS.

## Build checks

Use a separate clean virtual environment with Python 3.12. From the project root run

```sh
python -m pip install -r requirements.txt "pyinstaller>=6.12,<7"
python -m unittest -v
python launch.py --self-test
python packaging/build.py
```

The build replaces the generated dist/POD Sentinel directory. Keep personal files outside it. The script builds a native app directory and runs its self-test. The self-test loads web resources, time zone data, the platform adapter and the server configuration without reading credentials, launching a browser or opening the merchant database. The default tests use a simulated store. Set POD_NATIVE_TEST=1 for a separate synthetic credential test in an interactive OS account. It uses a unique target and removes it after testing.

The GitHub Actions workflow builds a per-user Windows installer and separate macOS packages on native runners. It uploads unsigned installers as workflow artifacts. Test Keychain prompts and shortcuts on an interactive Mac before release. Intel builds depend on runner availability and compatible Python wheels. See DISTRIBUTION.md for setup and limitations.

References include [GitHub runner architectures](https://docs.github.com/en/actions/reference/runners/github-hosted-runners), [PyInstaller resource paths](https://pyinstaller.org/en/stable/runtime-information.html), [Windows generic credentials](https://learn.microsoft.com/en-us/windows/win32/api/wincred/ns-wincred-credentialw) and [Keyring backends](https://keyring.readthedocs.io/en/latest/).
