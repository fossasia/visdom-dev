# Visdom design system

The start page, account forms, workspace dashboard and staff console use the same tokens. React imports [tokens.css](frontend/src/css/tokens.css) first. The gateway can serve the staff console without the React build, so [layout.html](gateway/app/admin/templates/sqladmin/layout.html) carries the same names and values.

## Palette

| Use | Tokens and values |
| --- | --- |
| Brand | `--vis-brand` `#3b5998`, hover `#24386b` |
| Primary actions, links and focus | `--vis-accent` `#2f6fed`, hover `#2559c9`. Selected surfaces use `#e6ecfa` and border `#cddaf3`. |
| Page, panel, inset and hover backgrounds | `#f5f5f5`, `#ffffff`, `#f0f0f0`, `#e6e6e6` respectively |
| Borders | `--vis-border` `#dedede`, strong `#cccccc` |
| Text | `--vis-text` `#333333`, muted `#6b6b6b`, white on accent |
| Dark surfaces | Ground `#0f1117`, raised `#1a1f2e`, hover `#2d3748`, slate `#4a5568`, secondary text `#e2e8f0` |
| Status | Success `#3f9d3f`, warning `#e0912f`, danger `#e5484d`. Use the stronger success and danger text tokens (`#1e7e34`, `#b52b27`) for small labels. |
| Status backgrounds | Pair the pale danger surface `#fbe9e9` with the strong danger text. Destructive buttons use a dark fill and hover red `#c9302c`. |

Visdom supplies the [base palette](https://github.com/fossasia/visdom/blob/2fbe14249dd1e02d25a3e0070e11f6dd5e12a215/py/visdom/static/css/base.css), [brand and selection colours](https://github.com/fossasia/visdom/blob/2fbe14249dd1e02d25a3e0070e11f6dd5e12a215/py/visdom/static/css/hparams.css) and [dark surfaces](https://github.com/fossasia/visdom/blob/2fbe14249dd1e02d25a3e0070e11f6dd5e12a215/py/visdom/static/css/error.css). The token files also define overlays and focus shadows for the hosted dashboard.

## Type, corners and shadows

Text, controls and code samples use `--vis-font-ui`. Its value is `system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif`. Icon glyphs keep their icon font.

Use 3px for small details (`--vis-radius-1`), 6px for controls (`--vis-radius-2`) and 8px for cards (`--vis-radius-3`). The flat, pill and round tokens give square corners, capsules and circles. Use `--vis-shadow-1` for resting panels and `--vis-shadow-2` for floating surfaces. Focus and selection have their own shadow tokens so a change to elevation cannot hide a focus indicator.

## Toasts

Use the values from Visdom's [toast module](https://github.com/fossasia/visdom/blob/2fbe14249dd1e02d25a3e0070e11f6dd5e12a215/js/toasts/toast.less). Info is `#337ab7`, success `#5cb85c`, warning `#f0ad4e` and error `#d9534f`. A toast has white text, a 4px radius, the toast shadow and a white progress bar at 70% opacity. The success pill has a white surface, `#2a2a2a` text, a `#e0e0e0` border and the 999px pill radius.

## Changing a style

Use `var(--vis-...)` in CSS, React styles, inline SVG charts and staff templates. Choose by role, including for borders, shadows and state changes. For a genuinely missing role, add one token to both blocks first, update this guide and check it on both surfaces. Keep component spacing, dimensions, chart data and motion local. Follow the [UI token guide](.agents/skills/ui-tokens/SKILL.md) to check a change.
