---
name: ui-tokens
description: Use when changing colours, typography, corners or shadows on any public page, dashboard view or staff screen.
---

# Change a UI style

1. Find the role in [DESIGN.md](../../../DESIGN.md) and [tokens.css](../../../frontend/src/css/tokens.css). Use its custom property in CSS, JSX and chart fills or strokes. Pages that share a form or layout inherit its styling.
2. Use the same role in [staff templates](../../../gateway/app/admin/templates/sqladmin). For a missing role, edit only [tokens.css](../../../frontend/src/css/tokens.css). Run `npm run tokens:sync` and `npm run lint` in `frontend/`. Include the updated [staff copy](../../../gateway/app/admin/templates/sqladmin/layout.html) with the change. Keep toast colours, corners and shadows in step with Visdom's toast module.
3. From the repository root, review named colours, gradients, inline declarations, font stacks and shapes. Check dynamic plot styles too.

   ```sh
   rg -ni 'font-family|fontFamily|border(-[a-z-]+)?-radius|borderRadius|box-shadow|boxShadow' frontend/src gateway/app/admin/templates -g '*.css' -g '*.jsx' -g '*.html'
   ```

4. Check the affected routes at 375px and 1280px. Check focus, hover and any alerts on both widths. For a shared token change cover every page in [the React router](../../../frontend/src/App.jsx), both legal documents, dashboard tabs and staff sign-in and views. Use the same throwaway records and viewport before and after. Attach the comparisons to the pull request.
