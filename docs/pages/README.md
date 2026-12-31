# JARVIS Personal Assistant — Static Legal & Branding Pages

Zero-dependency static pages for **Google Auth Platform → Branding**:

- `index.html` — Homepage
- `privacy.html` — Privacy Policy (covers all 7 OAuth scopes from `src/jarvis/connectors/oauth.py`)
- `terms.html` — Terms of Service

## Deploy Free Forever on GitHub Pages (keeps `JARVIS-v1` private)

1. Create a tiny **public** GitHub repository named `jarvis-legal` under `pradiqx`.
2. Upload `index.html`, `privacy.html`, and `terms.html` to its `main` branch root.
3. Open **Settings → Pages** → **Deploy from a branch** → Branch: `main`, Folder: `/ (root)` → **Save**.
4. Use these HTTPS URLs in **Google Auth Platform → Branding** (`https://console.cloud.google.com/auth/branding`):
   - **Homepage**: `https://pradiqx.github.io/jarvis-legal/`
   - **Privacy Policy**: `https://pradiqx.github.io/jarvis-legal/privacy.html`
   - **Terms of Service**: `https://pradiqx.github.io/jarvis-legal/terms.html`

> **Note on Google `Authorized domains`:** Google Auth Platform may reject shared suffixes like `github.io` with *"must be a top private domain"*. If it blocks saving, attach a custom domain you own (via GitHub Pages `CNAME` + Google Search Console TXT verification).
