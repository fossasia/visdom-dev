/* Copyright 2017-present, The Visdom Authors */

import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Register from '../Register';

const mocks = vi.hoisted(() => ({
  api: { get: vi.fn(), post: vi.fn() },
  register: vi.fn(),
  login: vi.fn(),
  redirectAfterAuth: vi.fn(),
}));

vi.mock('../../context/AuthContext', () => ({
  api: mocks.api,
  useAuth: () => ({
    register: mocks.register,
    login: mocks.login,
  }),
}));

vi.mock('../../utils/helpers', () => ({
  resolvePostAuthTarget: () => '/',
  redirectAfterAuth: mocks.redirectAfterAuth,
}));

describe('Register Page - Username Availability', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.api.get.mockImplementation((url) => {
      if (url === '/auth/generate-username') {
        return Promise.resolve({ data: { username: 'auto_user_1' } });
      }
      return Promise.resolve({ data: { available: true } });
    });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  const renderRegister = () =>
    render(
      <MemoryRouter initialEntries={['/register']}>
        <Routes>
          <Route path="/register" element={<Register />} />
        </Routes>
      </MemoryRouter>
    );

  it('reports "Available" when custom username check succeeds and is available', async () => {
    const user = userEvent.setup();
    mocks.api.get.mockImplementation((url) => {
      if (url === '/auth/generate-username') {
        return Promise.resolve({ data: { username: 'auto_user_1' } });
      }
      if (url === '/auth/username-availability') {
        return Promise.resolve({ data: { available: true } });
      }
      return Promise.reject(new Error('not found'));
    });

    renderRegister();

    await user.click(screen.getByRole('button', { name: 'Choose my own' }));
    const input = screen.getByPlaceholderText('your_username');
    await user.type(input, 'my_new_username');

    expect(await screen.findByText('Available')).toBeInTheDocument();
  });

  it('reports "Already taken" when custom username check succeeds and is taken', async () => {
    const user = userEvent.setup();
    mocks.api.get.mockImplementation((url) => {
      if (url === '/auth/generate-username') {
        return Promise.resolve({ data: { username: 'auto_user_1' } });
      }
      if (url === '/auth/username-availability') {
        return Promise.resolve({ data: { available: false } });
      }
      return Promise.reject(new Error('not found'));
    });

    renderRegister();

    await user.click(screen.getByRole('button', { name: 'Choose my own' }));
    const input = screen.getByPlaceholderText('your_username');
    await user.type(input, 'taken_user');

    expect(await screen.findByText('Already taken')).toBeInTheDocument();
  });

  it('reports "Could not check availability." and allows retry when request fails (#58)', async () => {
    const user = userEvent.setup();
    mocks.api.get.mockImplementation((url) => {
      if (url === '/auth/generate-username') {
        return Promise.resolve({ data: { username: 'auto_user_1' } });
      }
      if (url === '/auth/username-availability') {
        return Promise.reject(new Error('Network disconnected'));
      }
      return Promise.reject(new Error('not found'));
    });

    renderRegister();

    await user.click(screen.getByRole('button', { name: 'Choose my own' }));
    const input = screen.getByPlaceholderText('your_username');
    await user.type(input, 'abcdef11');

    // Should NOT report "Already taken" when the request fails
    expect(await screen.findByText('Could not check availability.')).toBeInTheDocument();
    expect(screen.queryByText('Already taken')).not.toBeInTheDocument();
    const retryBtn = screen.getByRole('button', { name: 'Retry' });
    expect(retryBtn).toBeInTheDocument();

    // Now mock the next attempt to succeed
    mocks.api.get.mockImplementation((url) => {
      if (url === '/auth/username-availability') {
        return Promise.resolve({ data: { available: true } });
      }
      return Promise.resolve({ data: { username: 'auto_user_1' } });
    });

    await user.click(retryBtn);

    expect(await screen.findByText('Available')).toBeInTheDocument();
    expect(screen.queryByText('Could not check availability.')).not.toBeInTheDocument();
  });

  it('aborts in-flight check and resets checking state when switching back to auto or clearing input', async () => {
    vi.useFakeTimers();
    let capturedSignal;
    mocks.api.get.mockImplementation((url, config) => {
      if (url === '/auth/generate-username') {
        return Promise.resolve({ data: { username: 'auto_user_1' } });
      }
      if (url === '/auth/username-availability') {
        capturedSignal = config.signal;
        return new Promise(() => {});
      }
      return Promise.reject(new Error('not found'));
    });

    renderRegister();
    await act(async () => {});

    fireEvent.click(screen.getByRole('button', { name: 'Choose my own' }));
    const input = screen.getByPlaceholderText('your_username');
    fireEvent.change(input, { target: { value: 'alice_new' } });
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(capturedSignal.aborted).toBe(false);
    expect(screen.getByText('Checking availability...')).toBeInTheDocument();

    // Switch back to auto mode while request is in flight
    fireEvent.click(screen.getByRole('button', { name: 'Auto-generate' }));
    expect(capturedSignal.aborted).toBe(true);
    expect(screen.queryByText('Checking availability...')).not.toBeInTheDocument();

    // Switch back to custom mode, edit to < 3 chars, and verify checking state is cleared
    fireEvent.click(screen.getByRole('button', { name: 'Choose my own' }));
    fireEvent.change(screen.getByPlaceholderText('your_username'), { target: { value: 'ab' } });
    expect(screen.queryByText('Checking availability...')).not.toBeInTheDocument();
  });

  it('ignores stale response on A -> B -> A edits during debounce window', async () => {
    vi.useFakeTimers();
    let resolveFirst;
    let availabilityCalls = 0;
    mocks.api.get.mockImplementation((url) => {
      if (url === '/auth/generate-username') {
        return Promise.resolve({ data: { username: 'auto_user_1' } });
      }
      if (url === '/auth/username-availability') {
        availabilityCalls += 1;
        if (availabilityCalls === 1) {
          return new Promise((resolve) => { resolveFirst = resolve; });
        }
        return Promise.resolve({ data: { available: false } });
      }
      return Promise.reject(new Error('not found'));
    });

    renderRegister();
    await act(async () => {});

    fireEvent.click(screen.getByRole('button', { name: 'Choose my own' }));
    const input = screen.getByPlaceholderText('your_username');

    fireEvent.change(input, { target: { value: 'alice_new' } });
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(availabilityCalls).toBe(1);

    // Quickly edit A -> B -> A within debounce window
    fireEvent.change(input, { target: { value: 'alice_new1' } });
    fireEvent.change(input, { target: { value: 'alice_new' } });

    // Stale first request resolves while new debounce is still pending
    await act(async () => resolveFirst({ data: { available: true } }));

    expect(screen.getByText('Checking availability...')).toBeInTheDocument();
    expect(screen.queryByText('Available')).not.toBeInTheDocument();

    // Fresh check runs after 400ms and reports Already taken
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(availabilityCalls).toBe(2);
    expect(screen.getByText('Already taken')).toBeInTheDocument();
  });
});
