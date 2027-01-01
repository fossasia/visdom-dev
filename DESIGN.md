# Visdom design system

The start page, account forms, workspace dashboard and staff console use the same tokens. Define colours, type, corners and shadows only in [tokens.css](frontend/src/css/tokens.css). React imports it first. The staff console can run without the React build, so a script copies that file into [layout.html](gateway/app/admin/templates/sqladmin/layout.html). Never edit the copy by hand.

## Classic blue

Use white panels on a light canvas. Workspace and staff navigation use the same blue background, white text and a white selected item with navy text. On a blue background, invert the primary button to white with navy text. Use pale blue for the account backdrop and chart headers. Keep green, amber and red for status, destructive actions and data series.

## Palette

| Use | Tokens and values |
| --- | --- |
| Navigation, primary buttons and links | `--vis-brand` `#3b5998`. Hover, headings and selected navigation text use `--vis-brand-hover` `#24386b`. |
| Focus, plots and usage meters | `--vis-accent` `#2f6fed` and `--vis-accent-hover` `#2559c9`. Use `--vis-accent-subtle` `#e6ecfa` for light blue surfaces and `--vis-accent-border` `#cddaf3` for their borders. |
| Page, panel, inset and hover backgrounds | `#f5f5f5`, `#ffffff`, `#f0f0f0`, `#e6e6e6` respectively |
| Borders | `--vis-border` `#dedede`, strong `#cccccc` |
| Text | `--vis-text` `#333333`, muted `#6b6b6b`, white on accent |
| Dark surfaces | Ground `#0f1117`, raised `#1a1f2e`, hover `#2d3748`, slate `#4a5568`, secondary text `#e2e8f0` |
| Status | Success `#3f9d3f`, warning `#e0912f`, danger `#e5484d`. Use `--vis-success-text`, `--vis-warning-text` and `--vis-danger-text` for small labels. |
| Status backgrounds | Pair the pale danger surface `#fbe9e9` with the strong danger text. Destructive buttons use a dark fill and hover red `#c9302c`. |

Visdom supplies the [base palette](https://github.com/fossasia/visdom/blob/2fbe14249dd1e02d25a3e0070e11f6dd5e12a215/py/visdom/static/css/base.css), [brand and selection colours](https://github.com/fossasia/visdom/blob/2fbe14249dd1e02d25a3e0070e11f6dd5e12a215/py/visdom/static/css/hparams.css) and [dark surfaces](https://github.com/fossasia/visdom/blob/2fbe14249dd1e02d25a3e0070e11f6dd5e12a215/py/visdom/static/css/error.css). The token file also defines overlays and focus shadows for the hosted dashboard.

## Type, corners and shadows

Text, controls and code samples use `--vis-font-ui`. Its value is `system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif`. Icon glyphs keep their icon font.

Use 3px for small details (`--vis-radius-1`), 6px for controls (`--vis-radius-2`) and 8px for cards (`--vis-radius-3`). The flat, pill and round tokens give square corners, capsules and circles. Use `--vis-shadow-1` for resting panels and `--vis-shadow-2` for floating surfaces. Focus and selection have their own shadow tokens so a change to elevation cannot hide a focus indicator.

## Toasts

Use the values from Visdom's [toast module](https://github.com/fossasia/visdom/blob/2fbe14249dd1e02d25a3e0070e11f6dd5e12a215/js/toasts/toast.less). Info is `#337ab7`, success `#5cb85c`, warning `#f0ad4e` and error `#d9534f`. A toast has white text, a 4px radius, the toast shadow and a white progress bar at 70% opacity. The success pill has a white surface, `#2a2a2a` text, a `#e0e0e0` border and the 999px pill radius.

## Changing a style

Use `var(--vis-...)` in CSS, React styles, inline SVG charts and staff templates. Choose by role, including for borders, shadows and state changes. Keep component spacing, dimensions, chart data and motion local. A new component should reuse an existing role. Add a token only when a role is genuinely missing.

1. Edit `frontend/src/css/tokens.css` and document any new role here.
2. From `frontend/`, run `npm run tokens:sync`. Commit the updated staff template with the source.
3. Run `npm run lint`. It checks that the staff copy matches, reports unknown token references and flags literal colour codes in the app and staff templates.
4. Follow the [UI token guide](.agents/skills/ui-tokens/SKILL.md) to compare desktop and phone views.
