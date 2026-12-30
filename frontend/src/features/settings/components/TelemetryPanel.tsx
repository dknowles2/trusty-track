import { useState } from 'react';
import { useQuery } from 'urql';
import Modal from '../../../components/ui/Modal';
import { NEEDS_OPERATOR_PIN_MESSAGE } from '../../core/roleMessage';
import { errorText } from '../../../utils/errors';

export const PUBLIC_STATS_DASHBOARD_URL = 'https://trusty-track.com/stats/';
export const PUBLIC_AGGREGATED_DATA_URL = 'https://stats.trusty-track.com/data.json';

const TELEMETRY_PREVIEW_QUERY = /* GraphQL */ `
  query TelemetryPreview {
    telemetryPreview
  }
`;

interface TelemetryPanelProps {
  enabled: boolean;
  envDisabled: boolean;
  lastSentAt: string | null;
  isEditing: boolean;
  disabled?: boolean;
  onChange: (enabled: boolean) => void;
}

function formatSentTime(iso: string): string {
  const parsed = new Date(iso);
  return Number.isNaN(parsed.getTime()) ? iso : parsed.toLocaleString();
}

export default function TelemetryPanel({
  enabled,
  envDisabled,
  lastSentAt,
  isEditing,
  disabled = false,
  onChange,
}: TelemetryPanelProps) {
  const [previewOpen, setPreviewOpen] = useState(false);

  const [previewResult] = useQuery<{ telemetryPreview: string }>({
    query: TELEMETRY_PREVIEW_QUERY,
    pause: !previewOpen,
    requestPolicy: 'network-only',
  });

  const checkboxDisabled = disabled || envDisabled;
  const effectiveChecked = envDisabled ? false : enabled;
  const operatorTitle = disabled && !envDisabled ? NEEDS_OPERATOR_PIN_MESSAGE : undefined;

  function statusSummary(): string {
    if (envDisabled) {
      return 'Disabled by environment variable or demo mode.';
    }
    if (!isEditing) {
      return enabled
        ? 'Not sent yet. Uncheck Share anonymous usage statistics before saving setup to opt out completely.'
        : 'Opted out — nothing will be sent when you save setup.';
    }
    if (!enabled) {
      return lastSentAt
        ? `Opted out — nothing more will be sent (last sent ${formatSentTime(lastSentAt)}).`
        : 'Opted out — nothing will be sent.';
    }
    return lastSentAt
      ? `Enabled — last sent ${formatSentTime(lastSentAt)}.`
      : 'Enabled — not sent yet.';
  }

  return (
    <div
      data-testid="telemetry-panel"
      style={{
        backgroundColor: 'var(--surface-color)',
        border: '1px solid var(--border-color)',
        borderRadius: '8px',
        padding: '1rem 1.25rem',
        marginBottom: '1.5rem',
      }}
    >
      <p style={{ marginTop: 0, marginBottom: '0.85rem', fontSize: '0.92rem', color: 'var(--text-color)' }}>
        Help improve Trusty Track by sharing anonymous statistics about your setup, race sizes,
        feature usage, and fastest hardware-timed runs. Results are published openly so
        organizations can compare derby trends and speeds.
      </p>

      <div
        style={{
          backgroundColor: 'var(--surface-hover-color)',
          border: '1px solid var(--border-color)',
          borderRadius: '6px',
          padding: '0.75rem 0.9rem',
          marginBottom: '0.85rem',
        }}
      >
        <label
          htmlFor="telemetry_enabled"
          title={operatorTitle}
          style={{
            display: 'flex',
            alignItems: 'flex-start',
            gap: '0.65rem',
            cursor: checkboxDisabled ? 'not-allowed' : 'pointer',
          }}
        >
          <input
            type="checkbox"
            id="telemetry_enabled"
            data-testid="telemetry-enabled-checkbox"
            checked={effectiveChecked}
            disabled={checkboxDisabled}
            title={operatorTitle}
            onChange={(e) => onChange(e.target.checked)}
            style={{ width: '1.15rem', height: '1.15rem', marginTop: '0.15rem', cursor: checkboxDisabled ? 'not-allowed' : 'pointer' }}
          />
          <span>
            <strong style={{ display: 'block', marginBottom: '0.2rem' }}>
              Share anonymous usage statistics
            </strong>
            <span style={{ fontSize: '0.85rem', color: 'var(--text-muted-color)', display: 'block' }}>
              {envDisabled
                ? 'Disabled by environment configuration (TRUSTYTRACK_TELEMETRY=0, DO_NOT_TRACK=1, or demo mode).'
                : isEditing
                  ? 'Reports run in the background when online and fail silently offline on race day. Unchecking clears your anonymous install ID.'
                  : 'Uncheck to opt out before anything is sent. Reports run in the background when online and fail silently offline on race day. Change anytime in Settings → Privacy.'}
            </span>
          </span>
        </label>
      </div>

      <div
        style={{
          display: 'inline-block',
          backgroundColor: 'var(--success-bg-color)',
          color: 'var(--success-color)',
          border: '1px solid var(--success-accent-color)',
          borderRadius: '5px',
          padding: '0.3rem 0.65rem',
          fontSize: '0.82rem',
          fontWeight: 600,
          marginBottom: '0.85rem',
        }}
      >
        <span aria-hidden="true">✓ </span>
        Never collects names, photos, locations, exact dates, or IP addresses
      </div>

      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          gap: '0.75rem 1.1rem',
          paddingTop: '0.75rem',
          borderTop: '1px solid var(--divider-color)',
          fontSize: '0.88rem',
        }}
      >
        <button
          type="button"
          className="secondary-btn"
          data-testid="telemetry-preview-btn"
          disabled={disabled}
          title={disabled ? NEEDS_OPERATOR_PIN_MESSAGE : undefined}
          onClick={() => setPreviewOpen(true)}
          style={{ padding: '0.3rem 0.7rem', fontSize: '0.85rem' }}
        >
          Preview exact data sent &rarr;
        </button>
        <a href={PUBLIC_STATS_DASHBOARD_URL} target="_blank" rel="noopener noreferrer">
          Public stats dashboard &#8599;
        </a>
        <a href={PUBLIC_AGGREGATED_DATA_URL} target="_blank" rel="noopener noreferrer">
          Aggregated data (JSON) &#8599;
        </a>
      </div>

      {!isEditing && !envDisabled && (
        <p
          data-testid="telemetry-before-save-note"
          style={{
            marginTop: '0.75rem',
            marginBottom: 0,
            fontSize: '0.82rem',
            color: 'var(--text-muted-color)',
          }}
        >
          Nothing is sent until you finish setup and save your settings.
        </p>
      )}

      <Modal
        isOpen={previewOpen}
        onClose={() => setPreviewOpen(false)}
        title="Data Sent by This Install"
        maxWidth="640px"
      >
        <p style={{ marginTop: 0, fontSize: '0.88rem', color: 'var(--text-muted-color)' }}>
          This is the <strong>exact JSON snapshot</strong> Trusty Track sends to{' '}
          <code>stats.trusty-track.com</code>. Your IP address is discarded at the edge and never
          stored.
        </p>

        {previewResult.fetching ? (
          <p data-testid="telemetry-preview-loading">Loading snapshot preview...</p>
        ) : previewResult.error ? (
          <p data-testid="telemetry-preview-error" style={{ color: 'var(--error)' }}>
            {errorText(previewResult.error, 'Could not load preview.')}
          </p>
        ) : (
          <pre
            data-testid="telemetry-preview-json"
            tabIndex={0}
            style={{
              backgroundColor: 'var(--surface-alt-color)',
              border: '1px solid var(--border-color)',
              borderRadius: '6px',
              padding: '0.85rem',
              fontSize: '0.8rem',
              fontFamily: "'Roboto Mono', monospace",
              overflow: 'auto',
              maxHeight: '340px',
              margin: '0 0 0.85rem 0',
            }}
          >
            {previewResult.data?.telemetryPreview}
          </pre>
        )}

        <div
          style={{
            backgroundColor: 'var(--surface-alt-color)',
            border: '1px solid var(--divider-color)',
            borderRadius: '5px',
            padding: '0.6rem 0.75rem',
            fontSize: '0.82rem',
            color: 'var(--text-muted-color)',
            marginBottom: '1rem',
          }}
        >
          <strong>Status:</strong> {statusSummary()}
        </div>

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem' }}>
          <div style={{ display: 'flex', gap: '1rem', fontSize: '0.85rem' }}>
            <a href={PUBLIC_STATS_DASHBOARD_URL} target="_blank" rel="noopener noreferrer">
              Public dashboard &#8599;
            </a>
            <a href={PUBLIC_AGGREGATED_DATA_URL} target="_blank" rel="noopener noreferrer">
              Aggregated JSON &#8599;
            </a>
          </div>
          <button type="button" className="secondary-btn" onClick={() => setPreviewOpen(false)}>
            Close
          </button>
        </div>
      </Modal>
    </div>
  );
}
