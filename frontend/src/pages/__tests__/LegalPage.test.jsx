/* Copyright 2017-present, The Visdom Authors */

import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { UPDATED } from '../../content/legal';
import LegalPage from '../LegalPage';

const sampleSections = [
  {
    heading: 'Overview',
    body: ['First paragraph of policy.', 'Second paragraph of policy.'],
  },
  {
    heading: 'Data Handling',
    body: ['Details about data storage.'],
  },
];

const LocationSpy = () => {
  const location = useLocation();
  return (
    <div data-testid="location-spy">
      {`${location.pathname}${location.search}|${JSON.stringify(location.state)}`}
    </div>
  );
};

describe('LegalPage', () => {
  it('renders the title, updated date, and all sections', () => {
    render(
      <MemoryRouter initialEntries={['/privacy']}>
        <LegalPage title="Privacy Policy" sections={sampleSections} />
      </MemoryRouter>
    );

    expect(document.title).toContain('Privacy Policy');
    expect(screen.getByRole('heading', { level: 1, name: 'Privacy Policy' })).toBeInTheDocument();
    expect(screen.getByText(`Last updated ${UPDATED}`)).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: 'Overview' })).toBeInTheDocument();
    expect(screen.getByText('First paragraph of policy.')).toBeInTheDocument();
    expect(screen.getByText('Second paragraph of policy.')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: 'Data Handling' })).toBeInTheDocument();
    expect(screen.getByText('Details about data storage.')).toBeInTheDocument();
  });

  it('preserves query parameters on back, privacy, and cookies links', () => {
    render(
      <MemoryRouter initialEntries={['/privacy?invite=abc&next=%2Fws']}>
        <LegalPage title="Privacy Policy" sections={sampleSections} />
      </MemoryRouter>
    );

    expect(screen.getByRole('link', { name: 'Back to sign in' })).toHaveAttribute(
      'href',
      '/login?invite=abc&next=%2Fws'
    );
    expect(screen.getByRole('link', { name: 'Privacy' })).toHaveAttribute(
      'href',
      '/privacy?invite=abc&next=%2Fws'
    );
    expect(screen.getByRole('link', { name: 'Cookies' })).toHaveAttribute(
      'href',
      '/cookies?invite=abc&next=%2Fws'
    );
  });

  it('forwards location.state.from when navigating via links', () => {
    const returnTo = { pathname: '/share/xyz', search: '?token=1' };

    render(
      <MemoryRouter
        initialEntries={[{ pathname: '/privacy', search: '?src=login', state: { from: returnTo } }]}
      >
        <Routes>
          <Route
            path="/privacy"
            element={<LegalPage title="Privacy Policy" sections={sampleSections} />}
          />
          <Route path="/login" element={<LocationSpy />} />
          <Route path="/cookies" element={<LocationSpy />} />
        </Routes>
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('link', { name: 'Cookies' }));
    expect(screen.getByTestId('location-spy')).toHaveTextContent(
      `/cookies?src=login|${JSON.stringify({ from: returnTo })}`
    );
  });
});
