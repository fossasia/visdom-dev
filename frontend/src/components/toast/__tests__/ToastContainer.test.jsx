/* Copyright 2017-present, The Visdom Authors */

import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ unsubscribe: vi.fn() }));

vi.mock('../toastBus', async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    subscribeToasts: (fn) => {
      const unsubscribe = actual.subscribeToasts(fn);
      mocks.unsubscribe.mockImplementation(unsubscribe);
      return mocks.unsubscribe;
    },
  };
});

import ToastContainer from '../ToastContainer';
import { dismissToast, showToast } from '../toastBus';

const EXIT_ANIMATION_MS = 200;

const show = (...args) => {
  let id;
  act(() => {
    id = showToast(...args);
  });
  return id;
};

describe('ToastContainer', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('renders nothing until a toast is shown', () => {
    render(<ToastContainer />);

    expect(document.querySelector('.visdom-toast-container')).not.toBeInTheDocument();
  });

  it('renders toasts from the bus into document.body, in the top-right by default', () => {
    const { container } = render(<ToastContainer />);

    show('Saved', 'success');

    const toast = screen.getByRole('status');
    expect(toast).toHaveTextContent('Saved');
    expect(toast).toHaveClass('visdom-toast-success');
    expect(container).not.toContainElement(toast);
    expect(toast.parentElement).toHaveClass('visdom-toast-container-top-right');
  });

  it('groups toasts by their position', () => {
    render(<ToastContainer />);

    show('First', 'info');
    show('Second', 'info', { position: 'bottom-center' });
    show('Third', 'info');

    const topRight = document.querySelector('.visdom-toast-container-top-right');
    const bottomCenter = document.querySelector('.visdom-toast-container-bottom-center');
    const topRightMessages = Array.from(
      topRight.querySelectorAll('.visdom-toast-message'),
      (message) => message.textContent
    );
    expect(topRightMessages).toEqual(['First', 'Third']);
    expect(within(bottomCenter).getByRole('status')).toHaveTextContent('Second');
  });

  it('passes shape and duration through to the toast', () => {
    render(<ToastContainer />);

    show('Copied', 'success', { shape: 'pill', duration: 0 });

    const toast = screen.getByRole('status');
    expect(toast).toHaveClass('visdom-toast-pill');
    act(() => vi.advanceTimersByTime(60000));
    expect(toast).toBeInTheDocument();
  });

  it('removes a toast when it is dismissed through the bus', () => {
    render(<ToastContainer />);

    const id = show('Saved', 'info', { duration: 0 });
    act(() => dismissToast(id));

    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    expect(document.querySelector('.visdom-toast-container')).not.toBeInTheDocument();
  });

  it('removes only the toast that finished its exit animation', () => {
    render(<ToastContainer />);

    show('Short', 'info', { duration: 1000 });
    show('Long', 'info', { duration: 0 });

    act(() => vi.advanceTimersByTime(1000 + EXIT_ANIMATION_MS));

    expect(screen.queryByText('Short')).not.toBeInTheDocument();
    expect(screen.getByText('Long')).toBeInTheDocument();
  });

  it('removes a toast after its dismiss button is clicked', () => {
    render(<ToastContainer />);

    show('Saved', 'info', { duration: 0 });
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss notification' }));
    act(() => vi.advanceTimersByTime(EXIT_ANIMATION_MS));

    expect(screen.queryByText('Saved')).not.toBeInTheDocument();
  });

  it('unsubscribes from the bus when unmounted', () => {
    mocks.unsubscribe.mockClear();
    const { unmount } = render(<ToastContainer />);

    unmount();
    show('Saved');

    expect(mocks.unsubscribe).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('Saved')).not.toBeInTheDocument();
  });
});
