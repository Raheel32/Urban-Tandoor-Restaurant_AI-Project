---
name: "Urban Tandoor"
description: "Warm editorial hospitality meets high-clarity kitchen operations for Karachi's Urban Tandoor customer ordering site and AI staff console."
---

## Overview

Urban Tandoor's design system pairs **warm, editorial Karachi hospitality** with **crisp, scannable operational clarity**. On the customer-facing site, generous linen surfaces, charred mahogany accents, and sharp-framed food photography evoke fire, smoke, and craft without dark-mode clutter. On the staff operations console, the same tokens shift into a high-clarity, two-column workspace built for fast order triage and seamless AI chat takeover.

- **Brand Personality:** Warm, direct, unpretentious, and responsive.
- **Design Style:** Editorial Warmth & Modern Utility — tonal surface layering, subtle 1px warm outlines, and high-contrast typography.

## Colors

The palette anchors on **Charred Mahogany** (`#5E1700` / `#7C2D12`) for primary actions and brand presence, paired with **Copper Amber** (`#9B4500`) for secondary highlights and warm **Linen** (`#FBF9F4`) surfaces. Status colors (`success`, `warning`, `error`) are reserved strictly for live kitchen timers, branch online indicators, and order states.

```yaml
colors:
  success: "#15803D"
  on-success: "#FFFFFF"
  success-container: "#DCFCE7"
  on-success-container: "#14532D"
  warning: "#B45309"
  on-warning: "#FFFFFF"
  warning-container: "#FEF3C7"
  on-warning-container: "#78350F"
  light:
    primary: "#5E1700"
    on-primary: "#FFFFFF"
    primary-container: "#7C2D12"
    on-primary-container: "#FFDBD0"
    secondary: "#9B4500"
    on-secondary: "#FFFFFF"
    secondary-container: "#FFDBCA"
    on-secondary-container: "#532200"
    tertiary: "#00334F"
    on-tertiary: "#FFFFFF"
    tertiary-container: "#CBE6FF"
    on-tertiary-container: "#001E30"
    error: "#BA1A1A"
    on-error: "#FFFFFF"
    error-container: "#FFDAD6"
    on-error-container: "#93000A"
    background: "#FBF9F4"
    on-background: "#1B1C19"
    surface: "#FBF9F4"
    surface-dim: "#DBDAD5"
    surface-bright: "#FBF9F4"
    surface-container-lowest: "#FFFFFF"
    surface-container-low: "#F5F3EE"
    surface-container: "#F0EEE9"
    surface-container-high: "#EAE8E3"
    surface-container-highest: "#E4E2DD"
    on-surface: "#1B1C19"
    surface-variant: "#F9DCD4"
    on-surface-variant: "#55423D"
    outline: "#89726C"
    outline-variant: "#DCC1B9"
    inverse-surface: "#30312E"
    inverse-on-surface: "#F2F1EC"
    inverse-primary: "#FFB59E"
  dark:
    primary: "#FFB59E"
    on-primary: "#5E1700"
    primary-container: "#7C2D12"
    on-primary-container: "#FFDBD0"
    secondary: "#FFB68E"
    on-secondary: "#532200"
    secondary-container: "#763300"
    on-secondary-container: "#FFDBCA"
    tertiary: "#97CCF9"
    on-tertiary: "#003450"
    tertiary-container: "#004B71"
    on-tertiary-container: "#CBE6FF"
    error: "#FFB4AB"
    on-error: "#690005"
    error-container: "#93000A"
    on-error-container: "#FFDAD6"
    background: "#131411"
    on-background: "#E4E2DD"
    surface: "#131411"
    surface-dim: "#131411"
    surface-bright: "#393936"
    surface-container-lowest: "#0E0E0C"
    surface-container-low: "#1B1C19"
    surface-container: "#1F201D"
    surface-container-high: "#2A2A27"
    surface-container-highest: "#343532"
    on-surface: "#E4E2DD"
    surface-variant: "#55423D"
    on-surface-variant: "#DCC1B9"
    outline: "#A48B85"
    outline-variant: "#55423D"
    inverse-surface: "#E4E2DD"
    inverse-on-surface: "#30312E"
    inverse-primary: "#9B4427"
```

## Typography

**Playfair** brings editorial warmth to display headlines and section titles, paired with **Bricolage Grotesque** for crisp, modern UI copy, chat bubbles, and kitchen controls. **Source Code Pro** handles order IDs, prep timers, and branch codes with `tabular-nums`.

```yaml
typography:
  display-lg:
    fontFamily: "Playfair"
    fontSize: 56px
    fontWeight: 700
    lineHeight: 62px
    letterSpacing: -1px
  display-lg-mobile:
    fontFamily: "Playfair"
    fontSize: 32px
    fontWeight: 700
    lineHeight: 38px
    letterSpacing: -0.5px
  headline-lg:
    fontFamily: "Playfair"
    fontSize: 36px
    fontWeight: 600
    lineHeight: 44px
    letterSpacing: -0.5px
  headline-lg-mobile:
    fontFamily: "Playfair"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 34px
    letterSpacing: -0.25px
  headline-md:
    fontFamily: "Playfair"
    fontSize: 26px
    fontWeight: 600
    lineHeight: 32px
    letterSpacing: -0.25px
  title-lg:
    fontFamily: "Bricolage Grotesque"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 28px
    letterSpacing: 0px
  title-md:
    fontFamily: "Bricolage Grotesque"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Bricolage Grotesque"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-md:
    fontFamily: "Bricolage Grotesque"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Bricolage Grotesque"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0.1px
  label-sm:
    fontFamily: "Bricolage Grotesque"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.25px
  mono-md:
    fontFamily: "Source Code Pro"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 18px
    letterSpacing: 0px
```

## Layout & Spacing

Customer pages use a **12-column Fixed-Max-Width Grid** (`1280px` max) with generous vertical section rhythm (`64px`–`80px`). The Staff Operations Console uses a **full-width 2-column split** with a compact top branch bar so incoming orders and live AI chat takeovers stay side-by-side without scrolling friction. All spacing follows a strict `4px` / `8px` base scale.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 64px
  page-margin: 32px
```

## Elevation & Depth

Hierarchy relies on **tonal surface layers** (`surface` → `surface-container-low` → `surface-container-lowest`) paired with crisp `1px` `outline-variant` borders. Avoid heavy drop shadows; reserve subtle elevation only for floating interactive chat cards and active order drawers.

## Shapes

Photography and editorial dish frames use sharp, confident **4px** corners (`rounded-sm`) to let the food photography shine, while cards use **12px** (`rounded-md`) and interactive buttons, status badges, and prompt chips use **pill** (`rounded-full`) geometry.

```yaml
rounded:
  sm: 4px
  DEFAULT: 8px
  md: 12px
  lg: 16px
  full: 9999px
```

## Motion & Micro-interaction

Interactive feedback is immediate (`120ms` ease-out) for status transitions, chip selection, and order confirmation buttons. Chat bubbles and drawer panels enter smoothly (`220ms`) and respect `prefers-reduced-motion`.

```yaml
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 220ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
```

## Voice & Content Strategy

- **Tone:** Warm, grounded, and conversational — natural Karachi English with authentic Roman Urdu (`2 chicken biryani aur ek mint margarita`) and Urdu (`اربن تندور`) touches where customers speak.
- **Capitalisation:** Sentence case for headings, buttons, and table headers.
- **Action Labels:** Verb-first outcomes (`Confirm order`, `Take over chat`, `Mark ready`, `Book a table`).
- **Numbers:** Currency in `Rs. 1,450` with `tabular-nums`; order IDs as `#UT-4821` in monospace.

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Badge** → `@components/badge.html` — `badge-numeric`, `badge-dot`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Tabs** → `@components/tabs.html` — `tabs-horizontal`, `tabs-with-icon`
