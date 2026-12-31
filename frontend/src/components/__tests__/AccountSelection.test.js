/* Copyright 2017-present, The Visdom Authors
 * SPDX-License-Identifier: Apache-2.0
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { runInNewContext } from 'node:vm';
import { afterEach, expect, it, vi } from 'vitest';
import { fireEvent } from '@testing-library/dom';

const template = name => readFileSync(resolve(import.meta.dirname, '../../../../gateway/app/admin/templates/sqladmin', name), 'utf8');
const parse = name => new DOMParser().parseFromString(template(name), 'text/html');
const script = parse('account_selection.html').querySelector('script');
const confirmation = parse('account_trash.html').querySelector('.ap-trash-review');

afterEach(() => document.body.replaceChildren());

function mount() {
  const rows = [
    ['anna', 'data-delete data-review="first" data-restore data-workspaces="solo"'],
    ['staff', ''],
    ['ben', 'data-restore'],
    ['cora', 'data-delete data-review="last"'],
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
    ${confirmation.outerHTML}`;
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
  expect(find('[name=review_anna]')).toHaveValue('first');
  expect(find('[name=review_cora]')).toHaveValue('last');
  expect(find('[name=review_ben]')).toBeNull();
  find('dialog button[type=button]').click();
  expect(dialog.close).toHaveBeenCalledOnce();
});

it('announces renewal failures in the open dialog and retries the same selection', async () => {
  const { find, dialog } = mount();
  find('[data-pick=delete]').click();
  find('[data-action=delete]').click();
  const form = find('dialog form');
  form.requestSubmit = vi.fn();
  const send = vi.fn().mockResolvedValue({ ok: false });
  const tab = { location: new URL(form.action), fetch: send, apToast: vi.fn() };
  const handlers = {};
  const renewal = [...parse('layout.html').scripts].find(tag => tag.textContent.includes('const RENEW_EVERY'));
  runInNewContext(renewal.textContent.replace('{{ staff_renew_interval_ms }}', '60000'), {
    window: tab, document: { addEventListener: (type, callback) => { handlers[type] = callback; } },
    URL, setInterval: vi.fn(),
  });
  const event = {
    target: form, submitter: find('dialog [type=submit]'),
    preventDefault: vi.fn(), stopImmediatePropagation: vi.fn(),
  };
  const reviewed = [...new FormData(form)];
  await handlers.submit(event);
  expect(dialog.querySelector('[role=alert]')).toHaveTextContent('Could not confirm your session');
  expect(tab.apToast).not.toHaveBeenCalled();
  expect(dialog.close).not.toHaveBeenCalled();
  expect(form.requestSubmit).not.toHaveBeenCalled();
  send.mockResolvedValue({ ok: true });
  await handlers.submit(event);
  expect(dialog.querySelector('[role=alert]')).toBeEmptyDOMElement();
  expect([...new FormData(form)]).toEqual(reviewed);
  expect(form.requestSubmit).toHaveBeenCalledWith(event.submitter);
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
