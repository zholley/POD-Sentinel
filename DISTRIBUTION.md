# POD Sentinel 1.2.0 distribution

## Publishing a new version

Update the version in app.py, web/app.js, packaging/macos.py, packaging/windows.iss, and the documentation. Merge the tested changes to main. Push a matching version tag such as `v1.2.0` only when ready to publish. The Native checks workflow builds Windows and Intel Mac on GitHub, requests Apple Silicon from Codemagic for the same tag, verifies the commit and package checksum, and publishes a GitHub release with versioned installer filenames and SHA-256 checksums after all jobs pass. Ordinary branch pushes and pull requests do not publish releases.

## Apple Silicon release setup

Add CODEMAGIC_APP_ID and CODEMAGIC_API_TOKEN under GitHub repository Settings > Secrets and variables > Actions. Use the app ID from the Codemagic app settings URL and the token from Codemagic Account settings. Keep tokens out of the repository. Leave automatic Codemagic triggers off to avoid duplicate builds.

Run Native checks manually on main for a full test without publishing. Routine branch pushes and pull requests use GitHub only. For releases, push a vX.Y.Z tag after merging the configuration and updating versions. If the Apple Silicon job fails, check the Codemagic build log and rerun failed jobs in GitHub. A rerun requests a fresh build and consumes build minutes.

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
