// Copyright 2017-present, The Visdom Authors
// SPDX-License-Identifier: Apache-2.0

import { spawnSync } from 'node:child_process';
import { copyFileSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import process from 'node:process';
import { expect, it } from 'vitest';

it('reports colours following quoted URLs and unknown tokens on continuation lines', () => {
  const root = mkdtempSync(join(tmpdir(), 'visdom-tokens-'));
  try {
    const css = ':root { --vis-brand: #3b5998; /* --vis-missing: #fff; */ }';
    const script = join(root, 'frontend/scripts/tokens.mjs');
    const staff = join(root, 'gateway/app/admin/templates/sqladmin');
    for (const dir of ['frontend/scripts', 'frontend/src/css', 'gateway/app/admin/templates/sqladmin']) {
      mkdirSync(join(root, dir), { recursive: true });
    }
    copyFileSync(join(import.meta.dirname, 'tokens.mjs'), script);
    writeFileSync(join(root, 'frontend/src/css/tokens.css'), css);
    writeFileSync(join(staff, 'layout.html'), '/* Begin shared tokens. */\n' + css + '\n/* End shared tokens. */');
    writeFileSync(join(root, 'frontend/src/sample.js'), [
      'const item = { url: "https://example.org", color: "#abcdef" };',
      "const icon = '//example.org'; // #ffffff",
      'const link = <a href="#abc">Home</a>;',
    ].join('\n'));
    writeFileSync(join(root, 'frontend/src/css/sample.css'), [
      '.first { color: var(',
      '  --vis-brand); }',
      '.second { color: var(',
      '  --vis-missing); }',
      '.third { background: url(https://example.org/icon.svg); color: #123; }',
    ].join('\n'));

    const result = spawnSync(process.execPath, [script], { encoding: 'utf8' });
    expect(result.status).toBe(1);
    expect(result.stderr.trim().split('\n').sort()).toEqual([
      'frontend/src/css/sample.css:4 Unknown token --vis-missing.',
      'frontend/src/css/sample.css:5 Use a shared token for #123.',
      'frontend/src/sample.js:1 Use a shared token for #abcdef.',
    ]);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
