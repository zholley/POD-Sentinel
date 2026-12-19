# Contributing to POD Sentinel

Bug reports, documentation fixes, and code contributions are welcome. Testing the installers on Intel and Apple Silicon Macs is especially helpful.

## Report a problem

[Open an issue](https://github.com/zholley/POD-Sentinel/issues/new) with your operating system, processor, app version, steps to reproduce, and what you expected and observed. Use made-up order examples. Remove tokens, names, order numbers, tracking links, and other customer information from any screenshots or logs.

## Submit a change

1. Fork the repository, clone your fork, and create a branch from main.
2. Use Python 3.12 in a virtual environment and run `python -m pip install -r requirements.txt`. See [platform setup](PLATFORMS.md).
3. Keep Printify access read-only. Share order logic across platforms and isolate OS integration in desktop.py. Preserve existing data paths and credential migration.
4. Add or update tests with temporary databases and synthetic credentials. Run `python -m unittest` and `python launch.py --self-test`. For interface changes, check both themes.
5. Open a pull request describing the change, the tests you ran, and any platforms you could not test. Link the relevant issue.

Keep local databases, snapshots, exports, credentials, and generated installers out of commits. Submit only work you have permission to contribute under the [MIT License](LICENSE).
