/* Copyright 2017-present, The Visdom Authors */

import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import Toast from '../Toast';

const EXIT_ANIMATION_MS = 200;

const renderToast = (props = {}) => {
  const onDismiss = vi.fn();
  const utils = render(<Toast message="Saved" onDismiss={onDismiss} {...props} />);
  return { ...utils, onDismiss };
};

describe('Toast', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  describe('rendering', () => {
    it('shows the message as a polite status by default', () => {
      renderToast();

      const toast = screen.getByRole('status');
      expect(toast).toHaveTextContent('Saved');
      expect(toast).toHaveAttribute('aria-live', 'polite');
      expect(toast).toHaveClass('visdom-toast', 'visdom-toast-info');
    });

    it.each(['success', 'info'])('renders a %s toast as a polite status', (type) => {
      renderToast({ type });

      const toast = screen.getByRole('status');
      expect(toast).toHaveAttribute('aria-live', 'polite');
      expect(toast).toHaveClass(`visdom-toast-${type}`);
    });

    it.each(['error', 'warning'])('renders a %s toast as an assertive alert', (type) => {
      renderToast({ type });

      const toast = screen.getByRole('alert');
      expect(toast).toHaveAttribute('aria-live', 'assertive');
      expect(toast).toHaveClass(`visdom-toast-${type}`);
    });

    it('shows an icon, a dismiss button and a progress bar for the default rect shape', () => {
      const { container } = renderToast();

      expect(container.querySelector('.visdom-toast-icon svg')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Dismiss notification' })).toBeInTheDocument();
      expect(container.querySelector('.visdom-toast-progress')).toHaveStyle({
        animationDuration: '4000ms',
      });
    });

    it('matches the progress bar to a custom duration', () => {
      const { container } = renderToast({ duration: 1500 });

      expect(container.querySelector('.visdom-toast-progress')).toHaveStyle({
        animationDuration: '1500ms',
      });
    });

    it('shows only the message for the pill shape', () => {
      const { container } = renderToast({ shape: 'pill' });

      expect(screen.getByRole('status')).toHaveClass('visdom-toast-pill');
      expect(screen.getByRole('status')).toHaveTextContent('Saved');
      expect(container.querySelector('.visdom-toast-icon')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Dismiss notification' })).not.toBeInTheDocument();
      expect(container.querySelector('.visdom-toast-progress')).not.toBeInTheDocument();
    });

    it('does not show a progress bar when duration is 0', () => {
      const { container } = renderToast({ duration: 0 });

      expect(container.querySelector('.visdom-toast-progress')).not.toBeInTheDocument();
    });
  });

  describe('auto-dismiss', () => {
    it('starts leaving after duration and calls onDismiss after the exit animation', () => {
      const { onDismiss } = renderToast({ duration: 1000 });

      act(() => vi.advanceTimersByTime(999));
      expect(screen.getByRole('status')).not.toHaveClass('visdom-toast-leaving');

      act(() => vi.advanceTimersByTime(1));
      expect(screen.getByRole('status')).toHaveClass('visdom-toast-leaving');
      expect(onDismiss).not.toHaveBeenCalled();

      act(() => vi.advanceTimersByTime(EXIT_ANIMATION_MS));
      expect(onDismiss).toHaveBeenCalledTimes(1);
    });

    it('never dismisses itself when duration is 0', () => {
      const { onDismiss } = renderToast({ duration: 0 });

      act(() => vi.advanceTimersByTime(60000));

      expect(screen.getByRole('status')).not.toHaveClass('visdom-toast-leaving');
      expect(onDismiss).not.toHaveBeenCalled();
    });
  });

  describe('pausing on hover', () => {
    it('pauses the countdown while hovered and resumes with the time that was left', () => {
      const { container, onDismiss } = renderToast({ duration: 1000 });
      const toast = screen.getByRole('status');

      act(() => vi.advanceTimersByTime(400));
      fireEvent.mouseEnter(toast);
      expect(container.querySelector('.visdom-toast-progress')).toHaveStyle({
        animationPlayState: 'paused',
      });

      act(() => vi.advanceTimersByTime(5000));
      expect(toast).not.toHaveClass('visdom-toast-leaving');

      fireEvent.mouseLeave(toast);
      expect(container.querySelector('.visdom-toast-progress')).toHaveStyle({
        animationPlayState: 'running',
      });

      act(() => vi.advanceTimersByTime(599));
      expect(toast).not.toHaveClass('visdom-toast-leaving');

      act(() => vi.advanceTimersByTime(1));
      expect(toast).toHaveClass('visdom-toast-leaving');

      act(() => vi.advanceTimersByTime(EXIT_ANIMATION_MS));
      expect(onDismiss).toHaveBeenCalledTimes(1);
    });

    it('ignores hover when duration is 0', () => {
      const { onDismiss } = renderToast({ duration: 0 });
      const toast = screen.getByRole('status');

      fireEvent.mouseEnter(toast);
      fireEvent.mouseLeave(toast);
      act(() => vi.advanceTimersByTime(60000));

      expect(onDismiss).not.toHaveBeenCalled();
    });
  });

  describe('manual dismiss', () => {
    it('leaves and calls onDismiss once when the dismiss button is clicked', () => {
      const { container, onDismiss } = renderToast({ duration: 1000 });
      expect(container.querySelector('.visdom-toast-progress')).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: 'Dismiss notification' }));
      expect(screen.getByRole('status')).toHaveClass('visdom-toast-leaving');
      expect(container.querySelector('.visdom-toast-progress')).not.toBeInTheDocument();

      act(() => vi.advanceTimersByTime(EXIT_ANIMATION_MS));
      expect(onDismiss).toHaveBeenCalledTimes(1);
    });

    it('does not call onDismiss twice when the timer fires after a manual dismiss', () => {
      const { onDismiss } = renderToast({ duration: 1000 });

      fireEvent.click(screen.getByRole('button', { name: 'Dismiss notification' }));
      act(() => vi.advanceTimersByTime(5000));

      expect(onDismiss).toHaveBeenCalledTimes(1);
    });

    it('does not call onDismiss when unmounted before the duration ends', () => {
      const { onDismiss, unmount } = renderToast({ duration: 1000 });

      unmount();
      act(() => vi.advanceTimersByTime(5000));

      expect(onDismiss).not.toHaveBeenCalled();
    });

    it('does not call onDismiss when unmounted during the exit animation', () => {
      const { onDismiss, unmount } = renderToast({ duration: 0 });

      fireEvent.click(screen.getByRole('button', { name: 'Dismiss notification' }));
      unmount();
      act(() => vi.advanceTimersByTime(EXIT_ANIMATION_MS));

      expect(onDismiss).not.toHaveBeenCalled();
    });
  });
});
