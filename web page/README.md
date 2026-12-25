# MCP-CORE Personal — website

Simple, bilingual (TR/EN) PHP website for **MCP-CORE Personal** (Windows-only
personal MCP manager). Plain PHP + HTML + CSS + minimal vanilla JS. No
database, no framework, no admin panel.

## Structure

```
index.php          Homepage (hero, summary, 4-step flow, features, screens, download, FAQ)
changelog.php      Release notes (2.1.1 current; earlier releases retained)
docs.php           Quick-start documentation
privacy.php        Privacy page
includes/
  config.php       Version + download metadata + shared structural data
  i18n.php         TR/EN translation arrays (?lang=tr | ?lang=en)
  header.php       Shared <head> + navigation
  footer.php       Shared footer
downloads/mcp-core-personal/latest.json   Update metadata for the desktop app
assets/css/app.css assets/js/app.js
assets/img/screens/   In-app screenshots (see that folder's README)
assets/icons/      Logo / favicon
robots.txt sitemap.xml
```

## First deploy (once)

Upload the contents of this folder to `public_html/` so `index.php` sits at
`public_html/index.php`. Then, once:

1. Enable PHP for the domain (any modern PHP 7.4+ / 8.x).
2. Create the writable counter file **once**:
   - Make `data/` writable (`chmod 755 data`).
   - Upload `data/stats.json` with the current real totals (all zeros for a new site):
     `{ "downloads": 0, "rating_sum": 0, "rating_count": 0 }`
     (rating average = rating_sum / rating_count, shown to 1 decimal).
3. Upload the Windows installer to
   `downloads/mcp-core-personal/MCP-CORE-Personal-Setup-2.1.1.exe`
   (exact name, case-sensitive — the download button redirects to it).
   This release is intentionally unsigned. Keep the visible unsigned warning
   and published SHA-256 value intact so visitors can make an informed choice
   and verify the downloaded bytes.
   Note: the app requires the **.NET Desktop Runtime 8+** and the
   **WebView2 Runtime** on the user's machine; the installer checks for both.

## Updating the site — DO NOT reset the counters

> **`data/stats.json` is the live download/rating counter.** Re-uploading it
> overwrites the real numbers back to the seed. **When you update the site,
> do NOT upload `data/stats.json`** (and you don't need to re-upload the big
> `.exe` installer either — it rarely changes).

For the 2.1.1 deployment, build a single archive that includes the
installer:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build-release.ps1 `
  -InstallerPath .\downloads\mcp-core-personal\MCP-CORE-Personal-Setup-2.1.1.exe `
  -AllowUnsignedInstaller
```

The command verifies the PHP release constants, `latest.json`, checksum
sidecar, and installer bytes before producing
`release/mcpcorestudio-site-2.1.1.zip`. The archive excludes
`data/stats.json` and local tooling, so extracting it over the live site does
not reset counters. For later site-only updates, omit `-InstallerPath` and
`-AllowUnsignedInstaller`; that mode verifies the already-hosted installer and
keeps the large `.exe` out of the archive.

After a new release, update:
- `includes/config.php` → `APP_VERSION`, `INSTALLER_FILE`, `FILE_SIZE_TEXT`,
  `SHA256_TEXT`.
- `downloads/mcp-core-personal/latest.json` → `latest_version`, `sha256`,
  `file_size`, `download_url`, `release_date`.
- Upload the new installer next to `latest.json`.

The installer, `includes/config.php`, `latest.json`, changelog download target,
and checksum file must always move together in one deployment. For an unsigned
release, the explicit flag below records the decision while filename, size and
SHA-256 validation remain mandatory:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build-release.ps1 `
  -InstallerPath C:\release\MCP-CORE-Personal-Setup-2.1.1.exe `
  -AllowUnsignedInstaller
```

Omit `-AllowUnsignedInstaller` for future signed releases. In that mode the
packager also requires a valid Windows Authenticode trust result.

> Tip: if you edit `includes/config.php`, save it as **UTF-8 without BOM**.
> A BOM emits hidden bytes before headers and would break the download
> redirect (the endpoints now buffer output to tolerate this, but no-BOM is
> safest).

## Download counter & rating (real, no database)

The download count and the user rating are **live**, computed from
`data/stats.json` (flat file, locked writes — no database):

- `download.php` increments the counter on a real download, then redirects to
  the installer. All download buttons point to it.
- `rate.php` records one vote per visitor (cookie) and returns the live
  average. The hero stars are interactive (vanilla JS).
- `data/stats.json` is seeded with the carried-over real totals and grows with
  real usage. Both endpoints buffer output (`ob_start`) so a stray BOM in an
  edited include can't break the redirect/JSON.
- JSON-LD `aggregateRating` is emitted **only** when `rating_count > 0`.
- `data/` is blocked from direct web access via `data/.htaccess`.

## Screenshots

The homepage "Screens" section shows a styled placeholder for any missing
image, so the site never breaks. Drop real in-app screenshots into
`assets/img/screens/` using the filenames documented in that folder's README.

## Language

`?lang=tr` / `?lang=en`. Default is Turkish. The choice is remembered in a
cookie. Every visible string lives in `includes/i18n.php`.

## SEO and release checks

- Keep `SITE_URL`, canonical URLs, hreflang alternates and `sitemap.xml`
  aligned with the production HTTPS hostname.
- After deployment, validate the home page with Google Rich Results Test and
  inspect both Turkish and English canonical URLs in Search Console.
- Submit `/sitemap.xml` in Search Console after release-date changes.
- Run PageSpeed Insights for both mobile and desktop. The site reserves image
  dimensions, lazy-loads below-the-fold screenshots and ships no third-party
  JavaScript, but production hosting/cache configuration still affects field
  Core Web Vitals.
- Do not add fake ratings or hidden structured-data claims. The
  `SoftwareApplication` aggregate rating is emitted only when the same real
  aggregate is visible on the page.
