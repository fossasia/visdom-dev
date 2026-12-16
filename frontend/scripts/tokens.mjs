// Copyright 2017-present, The Visdom Authors
// SPDX-License-Identifier: Apache-2.0

import { globSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));
const source = 'frontend/src/css/tokens.css';
const staff = 'gateway/app/admin/templates/sqladmin/layout.html';
const read = path => readFileSync(join(root, path), 'utf8');
const css = read(source).trimEnd();
const template = read(staff);
const start = '/* Begin shared tokens. */';
const end = '/* End shared tokens. */';
const from = template.indexOf(start);
const to = template.indexOf(end);

if (from < 0 || to < from || template.lastIndexOf(start) !== from || template.lastIndexOf(end) !== to) {
  throw new Error('Expected one shared token block in ' + staff);
}

// SQLAdmin must work when the gateway is deployed without the frontend.
const before = template.slice(0, from + start.length);
const after = template.slice(to);
const synced = [before, css, after].join('\n');
if (synced !== template) {
  if (process.argv.includes('--write')) {
    writeFileSync(join(root, staff), synced);
  } else {
    console.error(staff + ' is out of date. Run npm run tokens:sync in frontend.');
    process.exitCode = 1;
  }
}

const names = new Set([...css.matchAll(/(--vis-[\w-]+)\s*:/g)].map(match => match[1]));
// Ignore links, URL fragments and inline comments when scanning for colours.
const literal = /#(?:[\da-f]{3,4}|[\da-f]{6}|[\da-f]{8})\b|\b(?:rgba?|hsla?|hwb|(?:ok)?l(?:ab|ch))\(/i;
const paths = ['frontend/src/**/*.{css,js,jsx,ts,tsx}', 'gateway/app/admin/templates/**/*.html'];
for (const file of globSync(paths, { cwd: root })) {
  const path = file.replaceAll('\\', '/');
  // Skip only the mirrored block, keeping the original line numbers.
  const text = path === staff
    ? before + template.slice(from + start.length, to).replace(/[^\n]/g, '') + after
    : read(path);
  for (const [i, line] of text.split('\n').entries()) {
    const report = message => {
      console.error(path + ':' + (i + 1) + ' ' + message);
      process.exitCode = 1;
    };
    if (path !== source) {
      const values = line.replace(/\b(?:href|to)\s*=\s*["'][^"']*["']|url\([^)]*\)|\/\/.*$|\/\*.*?\*\//gi, '');
      const colour = values.match(literal);
      if (colour) report('Use a shared token for ' + colour[0] + '.');
      if (/--vis-[\w-]+\s*:/.test(line)) report('Define shared tokens only in ' + source + '.');
    }
    for (const [, token] of line.matchAll(/var\(\s*(--vis-[\w-]+)/g)) {
      if (!names.has(token)) report('Unknown token ' + token + '.');
    }
  }
}
