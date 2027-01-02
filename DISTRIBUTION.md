# POD Sentinel 1.2.0 distribution

## Publishing a new version

Update the version in app.py, web/app.js, packaging/macos.py, packaging/windows.iss, and the documentation. Merge the tested changes to main. Push a matching version tag such as `v1.2.0` only when ready to publish. The Native checks workflow builds all three installers and publishes a GitHub release with versioned installer filenames and SHA-256 checksums after all jobs pass. Ordinary branch pushes and pull requests do not publish releases.

## Windows 10 and 11 x64
Choose Exit in the dashboard or tray before updating or uninstalling. Closing the browser leaves the app running. For older versions, use Ctrl+C in the console. If prompted, close the running copy and click Retry. Run the installer ending in Windows-x64-Setup.exe. Launch POD Sentinel from Start. The desktop shortcut is optional. Python and the required libraries are bundled. Windows may display an unknown publisher warning because this build is unsigned. Verify the file and source before installing.

## Building on Mac
The Mac build kit contains source code. On each target architecture, use a native Python 3.12 installation, Xcode Command Line Tools and an internet connection. Extract the ZIP, open Terminal in its folder and run:

    sh Build-Mac.command

The script builds one native installer under dist. Use arm64 on Apple Silicon and x86_64 on Intel. Alternatively, put the extracted project including .github into a private GitHub repository and run Native checks in Actions to build both architectures. Download each successful job's artifact. No account tokens are needed to build.

## Installing on Mac
After native testing, distribute the matching .pkg file. Open it with Installer and authorize installation in Applications. Open Applications > POD Sentinel > POD Sentinel.command. Python and libraries are bundled in Runtime. The launcher opens Terminal. These packages are unsigned and unnotarized. macOS may block them. Plan Developer ID signing and notarization before general distribution. Test installation, launch, Keychain access and upgrades on each supported Mac before sharing.

## First launch
Windows runs in the notification area. On macOS keep Terminal open. Only run one copy. Each recipient should use their own Printify token in Settings and select their own store. Credentials stay in Windows Credential Manager or macOS Keychain. Installing under an existing user account reuses that user's local data. Closing the browser does not stop the server. Use the power button in the header and choose Exit.

Share only the appropriate installer and these instructions. Keep your database, backups and credentials private. Windows uninstall leaves user data and credentials intact. To remove them intentionally use Settings > Local storage > Delete data and token before uninstalling. This also removes the local snapshot.
