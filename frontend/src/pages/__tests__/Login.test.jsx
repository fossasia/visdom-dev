/* Copyright 2017-present, The Visdom Authors */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ToastContainer from '../../components/toast/ToastContainer';
import Login from '../Login';
import ResetPassword from '../ResetPassword';

const mocks = vi.hoisted(() => ({
  login: vi.fn(),
  post: vi.fn(),
  auth: {},
  redirectAfterAuth: vi.fn(),
}));

vi.mock('../../context/AuthContext', () => ({
  api: { post: mocks.post },
  useAuth: () => ({ login: mocks.login, ...mocks.auth }),
}));

vi.mock('../../utils/helpers', async (importOriginal) => ({
  ...await importOriginal(),
  redirectAfterAuth: mocks.redirectAfterAuth,
}));

describe('Login', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.auth = {};
  });

  const renderLogin = (entry = '/login') =>
    render(
      <MemoryRouter initialEntries={[entry]}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/reset-password" element={<ResetPassword />} />
        </Routes>
        <ToastContainer />
      </MemoryRouter>
    );

  const submitLogin = async (email, password = 'password123') => {
    const user = userEvent.setup();
    await user.type(screen.getByPlaceholderText('you@example.com'), email);
    await user.type(screen.getByPlaceholderText('••••••••'), password);
    await user.click(screen.getByRole('button', { name: 'Sign In' }));
  };

  it('sends a regular account to the dashboard after signing in', async () => {
    mocks.login.mockResolvedValue({ id: 1, email: 'test@example.com' });

    renderLogin();
    await submitLogin('test@example.com');

    await waitFor(() => {
      expect(mocks.login).toHaveBeenCalledWith('test@example.com', 'password123');
      expect(mocks.redirectAfterAuth).toHaveBeenCalledWith('/', expect.any(Function));
    });
  });

  it('waits for the existing session before accepting sign-in', async () => {
    mocks.auth = { loading: true };
    const user = userEvent.setup();
    renderLogin();
    await user.type(screen.getByPlaceholderText('you@example.com'), 'staff@example.com');
    const password = screen.getByPlaceholderText('••••••••');
    await user.type(password, 'password123{Enter}');
    fireEvent.submit(password.form);

    expect(screen.getByRole('button', { name: 'Checking session...' })).toBeDisabled();
    expect(mocks.login).not.toHaveBeenCalled();
  });

  it('returns a refreshed staff session to its bookmarked page', async () => {
    mocks.auth = { user: { id: 1, has_staff_access: true }, loading: false };
    renderLogin('/login?next=%2Fadmin%2Fuser%2Flist%3Fpage%3D2%26sort%3Demail#results');
    await waitFor(() => expect(mocks.redirectAfterAuth).toHaveBeenCalledWith('/admin/user/list?page=2&sort=email#results', expect.any(Function)));
    expect(mocks.login).not.toHaveBeenCalled();
  });

  it('lets a signed-in account without staff access sign in as staff', async () => {
    mocks.auth = { user: { id: 1, email: 'someone@example.com', has_staff_access: false }, loading: false };
    mocks.login.mockResolvedValue({ id: 2, email: 'staff@example.com', has_staff_access: true });
    renderLogin('/login?next=%2Fadmin%2Fuser%2Flist');
    expect(await screen.findByText(/signed in as someone@example.com, which has no staff access/)).toBeInTheDocument();
    expect(mocks.redirectAfterAuth).not.toHaveBeenCalled();

    await submitLogin('staff@example.com');
    await waitFor(() => expect(mocks.redirectAfterAuth).toHaveBeenCalledWith('/admin/user/list', expect.any(Function)));
  });

  it.each([
    ['/login', '/admin/'],
    ['/login?next=%2F', '/'],
    [{ pathname: '/login', state: { from: '/' } }, '/'],
    [{ pathname: '/login', state: { from: '/share/invite' } }, '/share/invite'],
    ['/login?next=https%3A%2F%2Fexample.org%2F', '/admin/'],
  ])('sends staff signing in at %j to %s', async (entry, target) => {
    mocks.login.mockResolvedValue({ id: 1, email: 'staff@example.com', has_staff_access: true });
    renderLogin(entry);
    await submitLogin('staff@example.com');
    await waitFor(() => expect(mocks.redirectAfterAuth).toHaveBeenCalledWith(target, expect.any(Function)));
  });

  it('shows an error when login fails', async () => {
    mocks.login.mockRejectedValue(new Error('Invalid credentials'));

    renderLogin();
    await submitLogin('test@example.com', 'wrongpass');

    expect(
      await screen.findByText('Login failed. Please check your credentials.')
    ).toBeInTheDocument();
  });

  it('returns to sign-in after a staff member retries a password reset on the same link', async () => {
    const user = userEvent.setup();
    const detail = 'Staff accounts need a password of at least 12 characters.';
    mocks.post
      .mockRejectedValueOnce({ response: { status: 422, data: { detail } } })
      .mockResolvedValueOnce({ data: {} });
    renderLogin('/reset-password#token=reset-link');

    const password = screen.getByLabelText('New Password');
    expect(password).toHaveAccessibleDescription(/6 characters.*12.*staff/i);
    const confirm = screen.getByLabelText('Confirm Password');
    const save = screen.getByRole('button', { name: 'Set new password' });
    await user.type(password, 'a'.repeat(11));
    await user.type(confirm, 'a'.repeat(11));
    await user.click(save);

    expect(await screen.findByRole('alert')).toHaveTextContent(detail);
    expect(password).toHaveValue('a'.repeat(11));
    expect(confirm).toHaveValue('a'.repeat(11));
    await user.type(password, 'b');
    await user.type(confirm, 'b');
    await user.click(save);

    expect(mocks.post).toHaveBeenLastCalledWith('/auth/reset-password', {
      token: 'reset-link', password: 'a'.repeat(11) + 'b',
    });
    expect(await screen.findByRole('button', { name: 'Sign In' })).toBeVisible();
  });

  it('sets the browser tab title', () => {
    renderLogin();
    expect(document.title).toBe('Sign in · Visdom');
  });
});

