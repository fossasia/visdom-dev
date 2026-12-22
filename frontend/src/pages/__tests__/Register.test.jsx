/* Copyright 2017-present, The Visdom Authors */

import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';

const mocks = vi.hoisted(() => ({
  api: { get: vi.fn() },
  register: vi.fn(),
  login: vi.fn(),
}));

vi.mock('../../context/AuthContext', () => ({
  api: mocks.api,
  useAuth: () => ({ register: mocks.register, login: mocks.login }),
}));

import Register from '../Register';

let requests;

const deferred = () => {
  let resolve;
  const promise = new Promise((resolvePromise) => {
    resolve = resolvePromise;
  });
  return { promise, resolve };
};

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  requests = new Map();
  mocks.api.get.mockImplementation((path, config) => {
    if (path === '/auth/generate-username') {
      return Promise.resolve({ data: { username: 'suggested_name' } });
    }

    const request = deferred();
    requests.set(config.params.username, request);
    return request.promise;
  });
});

afterEach(() => {
  vi.useRealTimers();
});

describe('Register', () => {
  it('does not let a stale availability response replace the latest result', async () => {
    render(
      <MemoryRouter>
        <Register />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: 'Choose my own' }));
    const usernameInput = screen.getByPlaceholderText('your_username');
    fireEvent.change(usernameInput, { target: { value: 'older_name' } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(400);
    });

    fireEvent.change(usernameInput, { target: { value: 'latest_name' } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(400);
    });

    await act(async () => {
      requests.get('latest_name').resolve({ data: { available: true } });
      await requests.get('latest_name').promise;
    });
    expect(screen.getByText('Available')).toBeInTheDocument();

    await act(async () => {
      requests.get('older_name').resolve({ data: { available: false } });
      await requests.get('older_name').promise;
    });

    expect(screen.getByText('Available')).toBeInTheDocument();
  });

  it('blocks registration while the changed username is still being checked', async () => {
    render(
      <MemoryRouter>
        <Register />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: 'Choose my own' }));
    const usernameInput = screen.getByPlaceholderText('your_username');
    fireEvent.change(usernameInput, { target: { value: 'first_name' } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(400);
    });

    await act(async () => {
      requests.get('first_name').resolve({ data: { available: true } });
      await requests.get('first_name').promise;
    });
    expect(screen.getByText('Available')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Choose my own' }));
    expect(screen.getByText('Available')).toBeInTheDocument();

    fireEvent.change(usernameInput, { target: { value: 'second_name' } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(400);
    });

    const submit = screen.getByRole('button', { name: 'Create Account' });
    expect(submit).toBeDisabled();
    expect(mocks.register).not.toHaveBeenCalled();

    fireEvent.change(screen.getByPlaceholderText('you@example.com'), {
      target: { value: 'user@example.com' },
    });
    fireEvent.change(screen.getByPlaceholderText('Minimum 6 characters'), {
      target: { value: 'secure-password' },
    });
    fireEvent.change(screen.getByPlaceholderText('Re-enter password'), {
      target: { value: 'secure-password' },
    });

    await act(async () => {
      requests.get('second_name').resolve({ data: { available: true } });
      await requests.get('second_name').promise;
    });
    expect(submit).toBeEnabled();

    mocks.register.mockResolvedValue(undefined);
    mocks.login.mockResolvedValue(undefined);
    fireEvent.click(submit);

    await act(async () => {
      await Promise.resolve();
    });
    expect(mocks.register).toHaveBeenCalledWith('user@example.com', 'secure-password', 'second_name');
  });
});
