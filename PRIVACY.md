# Privacy Policy — Nebulocity Desktop

**Last updated:** December 1, 2026  
**Project:** Nebulocity Desktop (`https://github.com/aafuni/nebulocity-desktop`)  
**Companion Web Gallery:** `https://nebulocity.space`  
**Contact:** `aafuni@gmail.com`

---

## 1. Summary

**Nebulocity Desktop** (`Nebulocity.exe`) is an open-source, MIT-licensed Windows application for managing local astrophotography captures, planning imaging sessions, and optionally syncing finished observations to **nebulocity.space**.

- **Zero Telemetry or Tracking:** Nebulocity Desktop collects no analytics, crash telemetry, behavioral tracking, advertising identifiers, or background hardware identifiers.
- **No Unsolicited Uploads:** Raw sub-frames, stacked masters, local folder paths, and settings never leave your computer unless you explicitly sign in and initiate an upload or feedback submission.

---

## 2. Information Stored Locally on Your Device

Nebulocity Desktop stores its configuration locally on your PC in `nebulocity_desktop_settings.json` (which is excluded from source control). This includes:

- Local telescope raw folder paths, edited output folder paths, and companion tool paths (e.g., AstroStacker / AstroWizard).
- Observing site names, coordinates, timezones, and 360° horizon obstruction profiles entered in the Sky Planner.
- Local UI preferences (active filters, sort order, session status overrides, custom target names).
- **Authentication Credentials (Optional):** When you choose to sign in to `nebulocity.space`, your session token is encrypted at rest using the Windows Data Protection API (**DPAPI / `CryptProtectData`**) bound to your local Windows user account. Your plaintext password is never stored on disk.

---

## 3. Network Requests & Third-Party Services

Nebulocity Desktop only makes outbound HTTPS/HTTP requests for user-facing astrophotography features:

| Service / Domain | Purpose | When Triggered | Data Sent |
|---|---|---|---|
| `nebulocity.space` | Optional account sign-in (`/api/auth.php`), catalog browsing (`/api/catalog.php`), user-initiated image uploads (`/api/upload_fits.php`), observation starring (`/api/stars.php`), feedback reports (`/api/feedback.php`), observation downloads, and desktop version check (`/download/version.json`) | On startup/sync, tab browsing, or when you explicitly sign in, upload, star, download, or submit feedback | Standard HTTPS headers; account credentials/session cookie only when signed in; image files & FITS metadata only when you upload; message text only when you submit feedback |
| CDS Strasbourg (`alasky.cds.unistra.fr`, `alaskybis.cds.unistra.fr`) | Fetch public DSS2 / astronomical sky survey cutouts for the Sky Planner target framing view | When viewing a deep-sky target in the Sky Planner (can be disabled by setting Sky Survey to **Off**) | Target celestial coordinates (`RA`, `Dec`) and angular field of view |
| OpenStreetMap Nominatim (`nominatim.openstreetmap.org`), Open-Meteo (`geocoding-api.open-meteo.com`, `api.open-meteo.com`), `ip-api.com` | Resolve an observing site address/IP to latitude, longitude, elevation, and UTC timezone | **Only** when you explicitly click **Lookup** or **Auto-Detect Location (IP)** in the Site Manager dialog | Search query string (for address lookup) or IP request (for auto-detect) |
| `astrowizard.lukomatico.com` | Check static `version.json` files for companion AstroStacker / AstroWizard updates | On startup/Settings check | Standard HTTP GET request (no personal data) |
| External links (`ko-fi.com/aafuni`, `nebulocity.space/wiki/`) | Open documentation wiki or optional developer support page in your default web browser | **Only** when you click those menu items or buttons | Handled directly by your browser |

---

## 4. Data Retention, Control & Deletion

- **Local Data:** You can log out at any time from the account menu to clear your saved DPAPI session token, or delete `nebulocity_desktop_settings.json` to remove all local settings.
- **Uploaded Observations & Web Account Data:** If you created an account or published images on `nebulocity.space`, you can mark observations private, delete uploads directly from the site, or request full account/data removal by emailing **`aafuni@gmail.com`** or opening a request at **`https://github.com/aafuni/nebulocity-desktop/issues`**.

---

## 5. Code Signing Policy

Free open-source code signing for official releases is provided by **SignPath.io**, using certificates issued by the **SignPath Foundation**:

- Signed binaries are built exclusively on GitHub-hosted `windows-latest` runners from commits in `https://github.com/aafuni/nebulocity-desktop`.
- Only project maintainers approve release signing requests and publish signed assets to GitHub Releases.
- See also the web version of this policy at **`https://nebulocity.space/privacy.html`**.
