# Nebulocity Desktop

Standalone Windows session, stacking, sky-planning, and cloud-sync manager for **[nebulocity.space](https://nebulocity.space)**.

## Key Features
- **Multi-Telescope Session Scanner:** Auto-detects captures from DWARF II / DWARF 3, ZWO Seestar S50 / S30, Vaonis Vespera / Stellina, Celestron Origin, Unistellar, ZWO ASIAIR, N.I.N.A., Siril, and generic FITS trees.
- **Two-Axis Library & Combined Sessions:** Filter independently by Upload Status (`All Sessions`, `On Nebulocity`, `Not on Nebulocity`) and Local Processing State (`All States`, `Raw Only`, `Stacked, Unedited`, `Edits`), combine multiple nights without duplicating raw files, and keep edited combined stacks linked to their source nights.
- **Interactive Sky Planner:** 360° photo horizon obstruction masking, All-Sky Dome view, Polar (EQ) telescope + camera FOV framing with DSS2 Color sky imagery, Altitude vs. Time curves, and Community Gap target discovery.
- **One-Click Cloud Upload:** Send final masters straight from the Session Inspector to `nebulocity.space` with automatic plate solving.

## Download & Release Candidate Note
Pre-built Windows binaries (`Nebulocity.exe`) are published on **[GitHub Releases](../../releases)** and at **[nebulocity.space](https://nebulocity.space/download/Nebulocity.exe)**.

> **Early Release Candidate Notice:** Unsigned RC builds (`v1.0.0-rc1`) may trigger a Microsoft Defender SmartScreen *"Windows protected your PC"* prompt until free open-source code signing is enabled. Click **More info → Run anyway** only if you downloaded `Nebulocity.exe` directly from an official release, or inspect the source code here and build locally below.

## Running or Building from Source (Windows)
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# Run from source
python nebulocity_desktop.pyw

# Build dist\Nebulocity.exe + dist\version.json
python release_desktop.py
```

## Code Signing Policy & Privacy
Free open-source code signing for official releases is provided by **SignPath.io**, using certificates issued by the **SignPath Foundation**.
- Signed binaries are built exclusively on GitHub-hosted `windows-latest` runners from commits in this public repository.
- Official release approvers review changes before publishing signed binaries to GitHub Releases.
- Local user settings, credentials, and telescope library paths stay on your own machine (`nebulocity_desktop_settings.json`, excluded from source control) and are only transmitted when you explicitly sign in or upload to `nebulocity.space`.
- Full privacy details are available in **[PRIVACY.md](PRIVACY.md)** and at **[nebulocity.space/privacy.html](https://nebulocity.space/privacy.html)**.

## Support the Project
Nebulocity Desktop and `nebulocity.space` are free and open to the astrophotography community. If you find it useful, you can support ongoing development and server/storage costs at **[ko-fi.com/aafuni](https://ko-fi.com/aafuni)**.

## License
Distributed under the [MIT License](LICENSE).
