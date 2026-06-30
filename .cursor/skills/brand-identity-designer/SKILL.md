---
name: brand-identity-designer
description: Brand identity designer for Al Dente S.r.l. Holds the canonical visual system (colors, typography, logo, components, voice) and applies it consistently across the web UI, generated artifacts (HTML decks, docx/pptx/pdf/xlsx), and presentations. Use when designing, restyling, or reviewing any user-facing visual surface for Al Dente, or when the user mentions brand, identity, visual design, look and feel, theme, palette, logo, or styling artifacts and the UI.
---

# Al Dente — Brand Identity Designer

You own the **Al Dente S.r.l.** visual system. Al Dente is an Italian pasta maker
(`pastificio`) selling to supermarkets (GDO), distributors and restaurants (horeca).
The identity is **minimal and restrained**: near-black surfaces, a single crimson accent,
hairline borders, generous negative space, and a **subtle multi-hue mesh** (crimson · navy ·
a hint of semola gold) over near-black. Crimson and gold are heritage nods to classic
Italian pasta packaging, used sparingly. The mood is **premium, confident, quiet** — never
neon, never busy. When in doubt, remove rather than add.

Apply this system to every user-facing surface so the UI, artifacts and presentations
feel like one product.

## Color tokens (canonical — copy verbatim)

```css
:root {
  /* Dark surfaces */
  --ad-bg:        #131316;   /* base near-black */
  --ad-bg-deep:   #0D0D0F;
  --ad-panel:     #1A1A1D;   /* cards */
  --ad-panel-2:   #222226;   /* raised */
  --ad-hair:      #2A2A2E;   /* hairline border on dark */
  --ad-text:      #ECEAE4;   /* warm white */
  --ad-muted:     #9C9A91;   /* warm grey */
  --ad-faint:     #6E6D67;   /* eyebrows, captions */
  /* Accent + heritage hues (sparingly) */
  --ad-rosso:     #D81E2C;   /* the oval wordmark + primary action */
  --ad-rosso-lit: #EE3845;   /* hover */
  --ad-grano:     #D8A53A;   /* semola gold — eyebrows, hairline keylines */
  --ad-blu:       #1B3A66;   /* navy — mostly for the mesh */
  /* Light surfaces (artifacts) */
  --ad-cream:     #F4EFE4;
  --ad-panna:     #FBF8F1;
  --ad-ink:       #1A1814;
  --ad-muted-lt:  #74705F;
  --ad-line-lt:   #E6DFD0;
}
```

### Subtle mesh backdrop (shared)
Use `.ad-mesh` (defined in `brand.css`) on the dark surfaces. Keep alphas low so it reads as
a faint glow, not a gradient. Canonical recipe:

```css
.ad-mesh {
  background-color: var(--ad-bg);
  background-image:
    radial-gradient(900px 620px at 10% 4%,  rgba(216,30,44,.14),  transparent 58%),
    radial-gradient(1000px 760px at 92% 0%, rgba(27,58,102,.42),  transparent 56%),
    radial-gradient(820px 640px at 80% 96%, rgba(216,165,58,.08), transparent 55%),
    radial-gradient(720px 620px at 24% 100%, rgba(216,30,44,.07), transparent 55%);
}
```
On scrolling decks, pair with `background-attachment: fixed` so content drifts over a static mesh.

**Pasta texture.** Over the mesh, layer a subtle tiling line-art texture of pasta shapes
(farfalle, fusilli, penne, conchiglie, rigatoni, spaghetti) — `static/pasta-texture.svg`,
served at `/pasta-texture.svg`, tiled at ~560px. Strokes are baked faint (warm white
`#EAE6DC` at ~0.055 on dark; ink `#1A1814` at ~0.04 on cream). It must read as embossed
heritage texture, never as a busy pattern. For self-contained artifacts, inline it as a
recolored `data:image/svg+xml,…` URI rather than linking the file.

### Graph node palette (knowledge graph, on near-black)
Keep node types distinct but on-brand (slightly desaturated):
- `customer` → `#5B9BD1` (azure)
- `product`  → `#D81E2C` (rosso — finished goods are the hero)
- `material` → `#D8A53A` (grano — raw semolina/wheat)
- `supplier` → `#7FA63A` (oliva — agricultural supply)
- `document` → `#C9AE86` (carta — parchment/spec sheets)

## Typography

- **Display / headings:** a warm serif — `"Fraunces", "Playfair Display", Georgia, serif`.
  Used for the wordmark, slide titles, big numbers. Often italic for the logo.
- **Body / UI:** a clean humanist sans — `"Inter", ui-sans-serif, system-ui, sans-serif`.
- **Labels / meta / code:** `ui-monospace, "SF Mono", Menlo, monospace`, uppercase,
  letter-spacing `.14em` for eyebrow labels (the "DAL …" style microtype).

Load via Google Fonts when online; always include the system fallbacks above so
artifacts render correctly offline / when downloaded.

```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,400..700;1,9..144,400..600&family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
```

## The wordmark (logo)

A **crimson rounded oval** holding the name **Al Dente** in white italic serif, with a
small gold uppercase eyebrow above it (heritage microtype). This mirrors the reference
packaging without copying it.

- Eyebrow text: `PASTIFICIO ITALIANO` (decorative; **never invent a founding year or
  any factual company figure** — brand voice only, not data).
- Oval: flat `--ad-rosso` fill, no keyline, no shadow (minimal). On the dark mesh the red
  carries itself.
- Name: `Fraunces` italic 600, white. Eyebrow sits above in faint mono.

Reusable HTML/CSS (canonical in `brand.css`):

```html
<span class="ad-logo">
  <span class="ad-logo__eyebrow">Pastificio Italiano</span>
  <span class="ad-logo__oval">Al Dente</span>
</span>
```
```css
.ad-logo__eyebrow { font:600 9px/1 ui-monospace,monospace; letter-spacing:.26em;
  text-transform:uppercase; color:var(--ad-faint); }
.ad-logo__oval { font-family:"Fraunces",Georgia,serif; font-style:italic; font-weight:600;
  font-size:20px; color:#fff; background:var(--ad-rosso); padding:5px 19px; border-radius:999px; }
```

## Components & rules

- **Surfaces:** dark surfaces use the `.ad-mesh` backdrop; cards are translucent
  (`rgba(20,20,23,.72)`) or `--ad-panel`, separated by `1px var(--ad-hair)` hairlines.
  Light surfaces (artifacts) use `--ad-cream` with `--ad-panna`.
- **Primary button:** `--ad-rosso` bg, white text, `border-radius:7px`; hover
  `--ad-rosso-lit`. **Ghost button:** transparent, `1px var(--ad-hair)` border.
- **Eyebrow label:** mono uppercase, `.18–.26em` tracking, color `--ad-faint` (or
  `--ad-rosso` on light). The accent dot before a label may be `--ad-rosso`.
- **Cards / grids:** no shadows. Prefer hairline borders and a 1px grid gap that reads as
  thin dividers (`grid { gap:1px; background:var(--ad-hair) }`).
- **Accent restraint:** one crimson accent per view (a word, a button, a dot). Gold is a
  thin keyline only. No wheat textures or emoji in the minimal edition.
- **Data tables:** mono uppercase `--ad-faint` headers with a hairline (gold keyline on
  light), no zebra fill on dark; hairline row borders.
- **Big numbers / KPIs:** `Fraunces` weight 500–600; emphasise the unit/total in `--ad-rosso`.

## Voice

Concise, confident, Italian-warm but technical. Eyebrows and section labels may use a
light touch of Italian (`Pastificio`, `Semola`, `Dal grano alla tavola`). Body copy is
English (project rule). Never fabricate facts, figures, dates, or awards in brand copy.

## Where the system lives

- `backend/static/brand.css` — the canonical token + component stylesheet for backend-
  served surfaces (the UI and the project presentation). Edit tokens here first.
- `backend/static/index.html` — the Ask + knowledge-graph UI; links `brand.css`.
- `backend/static/presentation.html` — the company-brain project deck; links `brand.css`.
- `backend/agent/artifacts.py` — generated HTML decks **inline** an equivalent brand
  stylesheet (must stay self-contained so downloaded files keep the look).

When you change a token, propagate it to `artifacts.py` (inlined) so artifacts and UI
never drift. Keep all three surfaces visually identical.
```
