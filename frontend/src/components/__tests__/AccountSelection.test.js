/* Copyright 2017-present, The Visdom Authors
 * SPDX-License-Identifier: Apache-2.0
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { runInNewContext } from 'node:vm';
import { afterEach, expect, it, vi } from 'vitest';
import { fireEvent } from '@testing-library/dom';

const file = resolve(import.meta.dirname, '../../../../gateway/app/admin/templates/sqladmin/account_selection.html');
const script = new DOMParser().parseFromString(readFileSync(file, 'utf8'), 'text/html').querySelector('script');

afterEach(() => document.body.replaceChildren());

function mount() {
  const rows = [
    ['anna', 'data-delete data-restore data-workspaces="solo"'],
    ['staff', ''],
    ['ben', 'data-restore'],
    ['cora', 'data-delete'],
  ];
  document.body.innerHTML = `
    <section class="ap-trash-list">
      <div class="ap-account-card">
        <input type="search">
        <select><option selected>All</option><option>pro</option></select>
        <output></output><span data-count></span><span data-tip></span>
        <button data-pick="all">Select all shown</button>
        <button data-pick="delete">Select deletable</button>
        <button data-pick="clear">Clear</button>
        <button data-action="restore">Restore</button>
        <button data-action="delete">Delete for good</button>
        <input data-all type="checkbox">
        <table><tbody>
          ${rows.map(([name, actions]) => `
            <tr data-email="${name}@example.org" data-username="${name}" ${actions}>
              <td><input value="${name}" type="checkbox" ${actions ? '' : 'disabled'}></td>
              <td>${name}</td>
            </tr>`).join('')}
        </tbody></table>
      </div>
    </section>
    <dialog class="ap-trash-review"><form>
      <h2></h2><p></p><ul></ul><button type="button">Cancel</button><button type="submit"></button>
    </form></dialog>`;
  const find = selector => document.querySelector(selector);
  const dialog = find('dialog');
  dialog.showModal = vi.fn();
  dialog.close = vi.fn();
  const tab = new EventTarget();
  tab.getSelection = () => ({ isCollapsed: true });
  runInNewContext(script.textContent, { document, window: tab });
  return { find, dialog, tab, checked: () => [...document.querySelectorAll('tbody input:checked')].map(box => box.value) };
}

it('selects ranges by row, skips staff, and drops selections hidden by a live search', () => {
  const { find, checked, tab } = mount();
  find('tr:first-child td:last-child').click();
  expect(find('[data-all]').indeterminate).toBe(true);
  fireEvent.click(find('tr:last-child input'), { shiftKey: true });
  expect(checked()).toEqual(['anna', 'ben', 'cora']);
  expect(find('[data-all]').checked).toBe(true);
  expect(find('output')).toHaveTextContent('3 selected');
  fireEvent.input(find('[type=search]'), { target: { value: 'BEN' } });
  expect(checked()).toEqual(['ben']);
  find('[data-all]').click();
  expect(checked()).toEqual([]);
  find('[data-pick=all]').click();
  expect(checked()).toEqual(['ben']);
  fireEvent.input(find('[type=search]'), { target: { value: '' } });
  expect(checked()).toEqual(['ben']);
  tab.dispatchEvent(new Event('pageshow'));
  expect(checked()).toEqual([]);
});

it('reviews only eligible IDs and their workspaces, and keeps the review separate from later clicks', () => {
  const { find, checked, dialog } = mount();
  const remove = find('[data-action=delete]');
  expect(remove.disabled).toBe(true);
  find('[data-pick=all]').click();
  expect(remove.disabled).toBe(true);
  expect(find('[data-action=restore]').disabled).toBe(true);
  find('[data-pick=delete]').click();
  expect(checked()).toEqual(['anna', 'cora']);
  remove.click();
  expect(dialog.showModal).toHaveBeenCalledOnce();
  expect(find('h2')).toHaveTextContent('Delete 2 accounts for good?');
  expect(find('ul')).toHaveTextContent('anna@example.org — solo');
  expect(find('ul')).not.toHaveTextContent('ben@example.org');
  expect(find('button[type=submit]').value).toBe('delete');
  find('[data-pick=clear]').click();
  expect(checked()).toEqual([]);
  expect([...dialog.querySelectorAll('[name=row_ids]')].map(id => id.value)).toEqual(['anna', 'cora']);
  find('dialog button[type=button]').click();
  expect(dialog.close).toHaveBeenCalledOnce();
});

it('clears the selection on a filter change and waits for the updated results', () => {
  const { find, checked } = mount();
  find('[data-pick=delete]').click();
  fireEvent.change(find('select'), { target: { value: 'pro' } });
  expect(checked()).toEqual([]);
  find('[data-pick=delete]').click();
  expect(find('[data-action=delete]').disabled).toBe(true);
  expect(find('[data-tip]')).toHaveTextContent('Apply your filters');
});
