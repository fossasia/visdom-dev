/* Copyright 2017-present, The Visdom Authors */

import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import CheckoutModal from '../CheckoutModal';

const mocks = vi.hoisted(() => ({
  apiPost: vi.fn(),
  loadStripe: vi.fn(),
}));

vi.mock('../../../context/AuthContext', () => ({
  api: { post: mocks.apiPost },
}));

vi.mock('@stripe/stripe-js/pure', () => ({
  loadStripe: mocks.loadStripe,
}));

const PRO_PLAN = { id: 'pro', name: 'Pro' };

const createStripeStub = () => {
  const checkout = {
    mount: vi.fn(),
    destroy: vi.fn(),
  };
  const stripe = {
    createEmbeddedCheckoutPage: vi.fn().mockResolvedValue(checkout),
  };
  return { checkout, stripe };
};

describe('CheckoutModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('creates a checkout session, loads Stripe, mounts embedded checkout, uses the latest onComplete, and destroys on unmount', async () => {
    const { checkout, stripe } = createStripeStub();
    mocks.apiPost.mockResolvedValue({
      data: {
        publishable_key: 'pk_test_123',
        client_secret: 'cs_test_secret',
        session_id: 'cs_session_1',
      },
    });
    mocks.loadStripe.mockResolvedValue(stripe);

    const onClose = vi.fn();
    const initialComplete = vi.fn();
    const updatedComplete = vi.fn();

    const { rerender, unmount } = render(
      <CheckoutModal plan={PRO_PLAN} onClose={onClose} onComplete={initialComplete} />
    );

    expect(screen.getByText('Upgrade to Pro')).toBeInTheDocument();
    expect(screen.getByText('Opening the payment form...')).toBeInTheDocument();

    await waitFor(() => {
      expect(checkout.mount).toHaveBeenCalledTimes(1);
    });

    expect(mocks.apiPost).toHaveBeenCalledWith('/billing/checkout', { tier: 'pro' });
    expect(mocks.loadStripe).toHaveBeenCalledWith('pk_test_123');
    expect(screen.queryByText('Opening the payment form...')).not.toBeInTheDocument();

    const mountArg = checkout.mount.mock.calls[0][0];
    expect(mountArg).toBeInstanceOf(HTMLElement);

    const embeddedOptions = stripe.createEmbeddedCheckoutPage.mock.calls[0][0];
    expect(await embeddedOptions.fetchClientSecret()).toBe('cs_test_secret');

    rerender(<CheckoutModal plan={PRO_PLAN} onClose={onClose} onComplete={updatedComplete} />);
    expect(mocks.apiPost).toHaveBeenCalledTimes(1);

    embeddedOptions.onComplete();
    expect(initialComplete).not.toHaveBeenCalled();
    expect(updatedComplete).toHaveBeenCalledWith('cs_session_1');

    unmount();
    expect(checkout.destroy).toHaveBeenCalledTimes(1);
  });

  it('closes only via the Close button and not on backdrop clicks', async () => {
    const user = userEvent.setup();
    mocks.apiPost.mockImplementation(() => new Promise(() => {}));
    const onClose = vi.fn();

    render(<CheckoutModal plan={PRO_PLAN} onClose={onClose} onComplete={vi.fn()} />);

    const backdrop = document.body.querySelector('.gc-modal-overlay');
    expect(backdrop).not.toBeNull();
    await user.click(backdrop);
    expect(onClose).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: 'Close' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('displays API error details and falls back when detail is absent', async () => {
    mocks.apiPost.mockRejectedValueOnce({
      response: { data: { detail: 'Stripe checkout is not configured.' } },
    });

    const { unmount } = render(
      <CheckoutModal plan={PRO_PLAN} onClose={vi.fn()} onComplete={vi.fn()} />
    );

    expect(await screen.findByText('Stripe checkout is not configured.')).toBeInTheDocument();
    expect(screen.queryByText('Opening the payment form...')).not.toBeInTheDocument();
    expect(mocks.loadStripe).not.toHaveBeenCalled();
    unmount();

    mocks.apiPost.mockRejectedValueOnce(new Error('network down'));
    render(<CheckoutModal plan={PRO_PLAN} onClose={vi.fn()} onComplete={vi.fn()} />);

    expect(
      await screen.findByText('The payment form could not be opened. Try again shortly.')
    ).toBeInTheDocument();
  });

  it('shows the fallback error when loadStripe returns null or rejects', async () => {
    mocks.apiPost.mockResolvedValue({
      data: {
        publishable_key: 'pk_test_123',
        client_secret: 'cs_test_secret',
        session_id: 'cs_session_1',
      },
    });
    mocks.loadStripe.mockResolvedValueOnce(null);

    const { unmount } = render(
      <CheckoutModal plan={PRO_PLAN} onClose={vi.fn()} onComplete={vi.fn()} />
    );

    expect(
      await screen.findByText('The payment form could not be opened. Try again shortly.')
    ).toBeInTheDocument();
    expect(screen.queryByText('Opening the payment form...')).not.toBeInTheDocument();
    unmount();

    mocks.loadStripe.mockRejectedValueOnce(new Error('Stripe script blocked'));
    render(<CheckoutModal plan={PRO_PLAN} onClose={vi.fn()} onComplete={vi.fn()} />);

    expect(
      await screen.findByText('The payment form could not be opened. Try again shortly.')
    ).toBeInTheDocument();
  });

  it('destroys a late embedded checkout and skips Stripe setup if unmounted before async steps resolve', async () => {
    let resolveSession;
    mocks.apiPost.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveSession = resolve;
        })
    );

    const first = render(<CheckoutModal plan={PRO_PLAN} onClose={vi.fn()} onComplete={vi.fn()} />);
    first.unmount();

    await act(async () => {
      resolveSession({
        data: {
          publishable_key: 'pk_test_123',
          client_secret: 'cs_test_secret',
          session_id: 'cs_session_1',
        },
      });
    });
    expect(mocks.loadStripe).not.toHaveBeenCalled();

    const { checkout, stripe } = createStripeStub();
    let resolveCheckoutPage;
    stripe.createEmbeddedCheckoutPage.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveCheckoutPage = resolve;
        })
    );
    mocks.apiPost.mockResolvedValueOnce({
      data: {
        publishable_key: 'pk_test_123',
        client_secret: 'cs_test_secret',
        session_id: 'cs_session_2',
      },
    });
    mocks.loadStripe.mockResolvedValueOnce(stripe);

    const second = render(<CheckoutModal plan={PRO_PLAN} onClose={vi.fn()} onComplete={vi.fn()} />);
    await waitFor(() => {
      expect(stripe.createEmbeddedCheckoutPage).toHaveBeenCalledTimes(1);
    });

    second.unmount();
    await act(async () => {
      resolveCheckoutPage(checkout);
    });

    expect(checkout.destroy).toHaveBeenCalledTimes(1);
    expect(checkout.mount).not.toHaveBeenCalled();
  });

  it('skips embedded checkout creation if unmounted while loadStripe is pending', async () => {
    const { stripe } = createStripeStub();
    let resolveStripe;
    mocks.apiPost.mockResolvedValueOnce({
      data: {
        publishable_key: 'pk_test_123',
        client_secret: 'cs_test_secret',
        session_id: 'cs_session_3',
      },
    });
    mocks.loadStripe.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveStripe = resolve;
        })
    );

    const view = render(<CheckoutModal plan={PRO_PLAN} onClose={vi.fn()} onComplete={vi.fn()} />);
    await waitFor(() => {
      expect(mocks.loadStripe).toHaveBeenCalledWith('pk_test_123');
    });

    view.unmount();
    await act(async () => {
      resolveStripe(stripe);
    });

    expect(stripe.createEmbeddedCheckoutPage).not.toHaveBeenCalled();
  });
});
