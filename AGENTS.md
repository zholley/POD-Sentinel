# Maintaining POD Sentinel
- Keep order rules, Printify requests, SQLite schema and browser code shared across Windows and macOS. Printify remains read-only.
- Keep OS paths, native credentials, and browser startup in desktop.py. Keep Windows shortcuts in Setup.cmd. Use resource paths relative to the module and user data paths outside the distribution.
- Preserve the Windows data directory, existing shortcuts and verified DPAPI migration. Use only Windows Credential Manager or macOS Keychain for new tokens. Never log secrets or add a plaintext fallback.
- Test with temporary databases and synthetic credentials. Run python -m unittest and python launch.py --self-test. Native vault tests require a disposable target. Keep the Windows, Apple Silicon and Intel build matrix healthy.
- See PLATFORMS.md for build boundaries and known limitations. No Mac installer or publishing unless requested.
