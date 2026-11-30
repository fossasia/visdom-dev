/* Copyright 2017-present, The Visdom Authors */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Login from '../Login';

const mocks = vi.hoisted(() => ({
  login: vi.fn(),
  auth: {},
  target: '/',
  redirectAfterAuth: vi.fn(),
}));

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({ login: mocks.login, ...mocks.auth }),
}));

vi.mock('../../utils/helpers', () => ({
  isAdminTarget: (path) => path.startsWith('/admin/'),
  resolvePostAuthTarget: () => mocks.target,
  redirectAfterAuth: mocks.redirectAfterAuth,
}));

describe('Login', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.auth = {};
    mocks.target = '/';
  });

  const renderLogin = () =>
    render(
      <MemoryRouter initialEntries={['/login']}>
        <Routes>
          <Route path="/login" element={<Login />} />
        </Routes>
      </MemoryRouter>
    );

  it('logs in successfully and redirects after authentication', async () => {
    const user = userEvent.setup();
    mocks.login.mockResolvedValue({ id: 1, email: 'test@example.com' });

    renderLogin();

    await user.type(screen.getByPlaceholderText('you@example.com'), 'test@example.com');
    await user.type(screen.getByPlaceholderText('••••••••'), 'password123');
    await user.click(screen.getByRole('button', { name: 'Sign In' }));

    await waitFor(() => {
      expect(mocks.login).toHaveBeenCalledWith('test@example.com', 'password123');
      expect(mocks.redirectAfterAuth).toHaveBeenCalled();
    });
  });

  it('returns a refreshed staff session to its bookmarked page', async () => {
    mocks.auth = { user: { id: 1, has_staff_access: true }, loading: false };
    mocks.target = '/admin/user/list?page=2';
    renderLogin();
    await waitFor(() => expect(mocks.redirectAfterAuth).toHaveBeenCalledWith(mocks.target, expect.any(Function)));
    expect(mocks.login).not.toHaveBeenCalled();
  });

  it('lets a signed-in account without staff access sign in as staff', async () => {
    mocks.auth = { user: { id: 1, email: 'someone@example.com', has_staff_access: false }, loading: false };
    mocks.target = '/admin/user/list';
    renderLogin();
    expect(await screen.findByText(/signed in as someone@example.com, which has no staff access/)).toBeInTheDocument();
    expect(mocks.redirectAfterAuth).not.toHaveBeenCalled();
  });

  it('takes staff to the admin dashboard after signing in', async () => {
    const user = userEvent.setup();
    mocks.login.mockResolvedValue({ id: 1, email: 'staff@example.com', has_staff_access: true });
    renderLogin();
    await user.type(screen.getByPlaceholderText('you@example.com'), 'staff@example.com');
    await user.type(screen.getByPlaceholderText('••••••••'), 'password123456');
    await user.click(screen.getByRole('button', { name: 'Sign In' }));
    await waitFor(() => expect(mocks.redirectAfterAuth).toHaveBeenCalledWith('/admin/', expect.any(Function)));
  });

  it('keeps the page staff asked for', async () => {
    const user = userEvent.setup();
    mocks.target = '/workspaces';
    mocks.login.mockResolvedValue({ id: 1, email: 'staff@example.com', has_staff_access: true });
    renderLogin();
    await user.type(screen.getByPlaceholderText('you@example.com'), 'staff@example.com');
    await user.type(screen.getByPlaceholderText('••••••••'), 'password123456');
    await user.click(screen.getByRole('button', { name: 'Sign In' }));
    await waitFor(() => expect(mocks.redirectAfterAuth).toHaveBeenCalledWith('/workspaces', expect.any(Function)));
  });

  it('shows an error when login fails', async () => {
    const user = userEvent.setup();
    mocks.login.mockRejectedValue(new Error('Invalid credentials'));

    renderLogin();

    await user.type(screen.getByPlaceholderText('you@example.com'), 'test@example.com');
    await user.type(screen.getByPlaceholderText('••••••••'), 'wrongpass');
    await user.click(screen.getByRole('button', { name: 'Sign In' }));

    expect(
      await screen.findByText('Login failed. Please check your credentials.')
    ).toBeInTheDocument();
  });

  it('sets the browser tab title', () => {
    renderLogin();
    expect(document.title).toBe('Sign in · Visdom');
  });
});

