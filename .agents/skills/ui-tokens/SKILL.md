---
name: ui-tokens
description: Use when changing colours, typography, corners or shadows on any public page, dashboard view or staff screen.
---

# Change a UI style

1. Find the role in [DESIGN.md](../../../DESIGN.md) and [tokens.css](../../../frontend/src/css/tokens.css). Use its custom property in CSS, JSX and chart fills or strokes. Pages that share a form or layout inherit its styling.
2. Use the same role in [staff templates](../../../gateway/app/admin/templates/sqladmin). If a role is missing, add it to the React token block and its [staff mirror](../../../gateway/app/admin/templates/sqladmin/layout.html) with identical names and values. Keep toast colours, corners and shadows in step with Visdom's toast module.
3. From the repository root, scan authored styles for literals. Check hits outside the two token blocks, including inline declarations, named colours, gradients and dynamic plot styles.

   ```sh
   rg -ni '#([[:xdigit:]]{3,4}|[[:xdigit:]]{6}|[[:xdigit:]]{8})\b|\b(rgba?|hsla?|oklch|color-mix)\(' frontend/src gateway/app/admin/templates -g '*.css' -g '*.js' -g '*.jsx' -g '*.html' -g '!tokens.css'
   rg -ni 'font-family|fontFamily|border(-[a-z-]+)?-radius|borderRadius|box-shadow|boxShadow' frontend/src gateway/app/admin/templates -g '*.css' -g '*.jsx' -g '*.html'
   ```

4. Check the affected routes at 375px and 1280px. Check focus, hover and any alerts on both widths. For a shared token change cover every page in [the React router](../../../frontend/src/App.jsx), both legal documents, dashboard tabs and staff sign-in and views. Use the same throwaway records and viewport before and after. Attach the comparisons to the pull request.
