import { useLocation } from 'react-router-dom';
import { Icon } from '@mdi/react';
import { mdiInformationOutline } from '@mdi/js';
import { useChrome } from '../../../context/ChromeContext';

/**
 * Persistent top banner shown on the public demo (`initialConfig.demoMode`).
 *
 * Makes it immediately clear that the instance is shared across all current
 * visitors and resets automatically, so nobody enters real names or tries to
 * run an actual event on it.
 *
 * Hidden on full-screen display/ceremony views (`useChrome().hidden` or
 * `?projector=true`) to match `Navigation` and avoid pushing 100vh views off
 * screen, and hidden when printing via `.no-print`.
 */
export function DemoBanner({ enabled }: { enabled: boolean }) {
  const { hidden: chromeHidden } = useChrome();
  const location = useLocation();
  const isProjectorMode = new URLSearchParams(location.search).get('projector') === 'true';

  if (!enabled || chromeHidden || isProjectorMode) return null;

  return (
    <div className="demo-banner no-print" role="region" aria-label="Shared demo notice">
      <div className="container demo-banner-inner">
        <Icon path={mdiInformationOutline} size={0.75} className="demo-banner-icon" aria-hidden="true" />
        <span>
          <strong>Shared public demo</strong>
          {' — '}
          Everyone visiting shares this instance, and nothing is saved. Don&apos;t enter real names
          or run a real event here; photo uploads, imports, backups, and PINs are disabled.
        </span>
      </div>
    </div>
  );
}
