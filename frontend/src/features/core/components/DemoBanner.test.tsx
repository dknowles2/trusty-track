import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { useEffect } from 'react';
import { ChromeProvider, useChrome } from '../../../context/ChromeContext';
import { DemoBanner } from './DemoBanner';

function HideChrome({ children }: { children: React.ReactNode }) {
  const { setHidden } = useChrome();
  useEffect(() => {
    setHidden(true);
    return () => setHidden(false);
  }, [setHidden]);
  return <>{children}</>;
}

describe('DemoBanner', () => {
  it('renders nothing when demo mode is off', () => {
    render(
      <ChromeProvider>
        <MemoryRouter>
          <DemoBanner enabled={false} />
        </MemoryRouter>
      </ChromeProvider>,
    );

    expect(screen.queryByRole('region', { name: 'Shared demo notice' })).toBeNull();
  });

  it('explains that the demo is shared and ephemeral when demo mode is on', () => {
    render(
      <ChromeProvider>
        <MemoryRouter>
          <DemoBanner enabled />
        </MemoryRouter>
      </ChromeProvider>,
    );

    const banner = screen.getByRole('region', { name: 'Shared demo notice' });
    expect(banner.textContent).toContain('Shared public demo');
    expect(banner.textContent).toContain('Everyone visiting shares this instance');
    expect(banner.textContent).toContain('nothing is saved');
    expect(banner.className).toContain('no-print');
  });

  it('hides in projector mode', () => {
    render(
      <ChromeProvider>
        <MemoryRouter initialEntries={['/race/1/observation?projector=true']}>
          <DemoBanner enabled />
        </MemoryRouter>
      </ChromeProvider>,
    );

    expect(screen.queryByRole('region', { name: 'Shared demo notice' })).toBeNull();
  });

  it('hides when chrome is hidden for a full-screen view', () => {
    render(
      <ChromeProvider>
        <MemoryRouter>
          <HideChrome>
            <DemoBanner enabled />
          </HideChrome>
        </MemoryRouter>
      </ChromeProvider>,
    );

    expect(screen.queryByRole('region', { name: 'Shared demo notice' })).toBeNull();
  });
});
