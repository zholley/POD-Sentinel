# Maintaining POD Sentinel
- Make and test routine improvements in the local development folder only. Keep the GitHub staging copy, remote repository, version number, and published installers unchanged until the user explicitly requests a GitHub mirror or release. At that point, batch the accumulated changes into the requested update.
- Keep order rules, Printify requests, SQLite schema and browser code shared across Windows and macOS. Printify remains read-only.
- Keep OS paths, native credentials, and browser startup in desktop.py. Keep Windows shortcuts in Setup.cmd. Use resource paths relative to the module and user data paths outside the distribution.
- Preserve the Windows data directory, existing shortcuts and verified DPAPI migration. Use only Windows Credential Manager or macOS Keychain for new tokens. Never log secrets or add a plaintext fallback.
- Test with temporary databases and synthetic credentials. Run python -m unittest and python launch.py --self-test. Native vault tests require a disposable target. Keep the Windows, Apple Silicon and Intel build matrix healthy.
- See PLATFORMS.md for build boundaries and known limitations. No Mac installer or publishing unless requested.

## Future Windows installer work
- Detect a running POD Sentinel instance before updating or uninstalling. Prompt the user to close it and allow a retry. Closing the browser alone leaves the server running.
- Preserve credentials, settings, order history, and alert decisions across upgrades.
- Test upgrades and uninstalls with the app running and stopped. Avoid requiring a reboot whenever possible.
