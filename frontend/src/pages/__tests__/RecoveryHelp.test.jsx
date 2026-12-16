/* Copyright 2017-present, The Visdom Authors */
/* SPDX-License-Identifier: Apache-2.0 */

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { expect, it, vi } from 'vitest';
import { api } from '../../context/AuthContext';
import { PRIVACY } from '../../content/legal';
import ForgotPassword from '../ForgotPassword';
import LegalPage from '../LegalPage';

vi.mock('../../context/AuthContext', () => ({ api: { post: vi.fn() } }));

async function requestLink(emailEnabled, contact) {
  const user = userEvent.setup();
  api.post.mockResolvedValueOnce({ data: { email_enabled: emailEnabled, support_contact: contact } });
  render(<MemoryRouter><ForgotPassword /></MemoryRouter>);
  await user.type(screen.getByLabelText('Email Address'), 'member@example.org');
  await user.click(screen.getByRole('button', { name: 'Send reset link' }));
  return user;
}

it('offers help and a retry without sharing the account email with support', async () => {
  const url = 'https://help.example.org/contact?topic=Account';
  const user = await requestLink(true, url);
  const status = await screen.findByRole('status');
  expect(status).toHaveTextContent(/if an account exists/i);
  expect(status).toHaveTextContent(/spam/i);
  expect(status).toHaveTextContent(/once.*one hour/i);
  expect(screen.getByRole('link', { name: 'Contact support' })).toHaveAttribute('href', url);
  await user.click(screen.getByRole('button', { name: 'Request another link' }));
  expect(screen.getByLabelText('Email Address')).toHaveValue('member@example.org');
});

it('uses the configured support address when mail is unavailable', async () => {
  await requestLink(false, 'help@example.org');
  expect(await screen.findByRole('status')).toHaveTextContent(/cannot send reset emails/i);
  expect(screen.getByRole('link', { name: 'Contact support' }))
    .toHaveAttribute('href', 'mailto:help@example.org?subject=Password%20reset');
});

it.each([true, false])('omits contact links without a support address (mail enabled: %s)', async (enabled) => {
  await requestLink(enabled, '');
  expect(await screen.findByRole('status')).toBeVisible();
  expect(screen.queryByText(/contact support/i)).not.toBeInTheDocument();
  if (enabled) expect(screen.getByRole('button', { name: 'Request another link' })).toBeVisible();
});

it('explains the email provider on the privacy page', () => {
  render(<MemoryRouter><LegalPage title="Privacy" sections={PRIVACY} /></MemoryRouter>);
  expect(screen.getByText(/Gmail/)).toHaveTextContent(/email address/);
  const policy = screen.getByRole('link', { name: /google.*privacy/i });
  expect(policy).toHaveAttribute('href', 'https://policies.google.com/privacy');
  expect(policy).toHaveAttribute('referrerpolicy', 'no-referrer');
});
