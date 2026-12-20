# Brand assets

Fetched from whywontai.com on 2026-12-14.

| File | Source |
| --- | --- |
| `logo-full-green.png` | Wordmark (`logo-full-green.png` on the site). |
| `icon-192.png` | `/icon-192.png`, also listed in `site.webmanifest`. |

Colors used in the PDF, from the site's theme and CSS:

| Token | Value | Where it came from |
| --- | --- | --- |
| Paper | `#fbfaf7` | `theme-color` for light mode. |
| Ink | `#0d1119` | `theme-color` for dark mode, and the web manifest. |
| Mint | `#36dda0` | `--mint: oklch(80% .16 163)` converted to sRGB. |
| Mint deep | `#008760` | `--ring: oklch(55% .12 165)` converted to sRGB. |

`Branding.logo_path` overrides the wordmark file. If that path is missing, the PDF and the markdown fall back to the text wordmark `whywontai`. `Branding.user_logo_path` is drawn beside the Why Won't AI mark. The credit line is always included.
