import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { Provider } from 'urql';
import { fromValue } from 'wonka';
import TelemetryPanel, {
  PUBLIC_AGGREGATED_DATA_URL,
  PUBLIC_STATS_DASHBOARD_URL,
} from './TelemetryPanel';

function makeMockClient(previewJson = '{\n  "schema_version": 1\n}') {
  const executeQuery = vi.fn(() =>
    fromValue({
      data: { telemetryPreview: previewJson },
    }),
  );
  const client = {
    executeQuery,
    executeMutation: vi.fn(),
    executeSubscription: vi.fn(),
  } as unknown as Parameters<typeof Provider>[0]['value'];
  return { client, executeQuery };
}

describe('TelemetryPanel', () => {
  it('renders pre-checked opt-out toggle and transparency links in Initial Setup', () => {
    const onChange = vi.fn();
    const { client } = makeMockClient();

    render(
      <Provider value={client}>
        <TelemetryPanel
          enabled={true}
          envDisabled={false}
          lastSentAt={null}
          isEditing={false}
          onChange={onChange}
        />
      </Provider>,
    );

    const checkbox = screen.getByTestId('telemetry-enabled-checkbox') as HTMLInputElement;
    expect(checkbox.checked).toBe(true);
    expect(checkbox.disabled).toBe(false);
    expect(screen.getByTestId('telemetry-before-save-note')).toHaveTextContent(
      'Nothing is sent until you finish setup and save your settings.',
    );

    const dashboardLink = screen.getByRole('link', { name: /Public stats dashboard/i });
    expect(dashboardLink).toHaveAttribute('href', PUBLIC_STATS_DASHBOARD_URL);

    const dataLink = screen.getByRole('link', { name: /Combined summary data \(JSON\)/i });
    expect(dataLink).toHaveAttribute('href', PUBLIC_AGGREGATED_DATA_URL);

    fireEvent.click(checkbox);
    expect(onChange).toHaveBeenCalledWith(false);
  });

  it('disables and unchecks toggle when envDisabled is true', () => {
    const { client } = makeMockClient();
    render(
      <Provider value={client}>
        <TelemetryPanel
          enabled={true}
          envDisabled={true}
          lastSentAt={null}
          isEditing={true}
          onChange={vi.fn()}
        />
      </Provider>,
    );

    const checkbox = screen.getByTestId('telemetry-enabled-checkbox') as HTMLInputElement;
    expect(checkbox.checked).toBe(false);
    expect(checkbox.disabled).toBe(true);
    expect(screen.getByText(/Turned off by a startup setting/i)).toBeInTheDocument();
  });

  it('fetches and displays the exact JSON snapshot only when preview modal opens', () => {
    const { client, executeQuery } = makeMockClient(
      '{\n  "schema_version": 1,\n  "install_id": "<generated-on-save>"\n}',
    );
    render(
      <Provider value={client}>
        <TelemetryPanel
          enabled={true}
          envDisabled={false}
          lastSentAt="2026-02-14T18:00:00Z"
          isEditing={true}
          onChange={vi.fn()}
        />
      </Provider>,
    );

    expect(executeQuery).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId('telemetry-preview-btn'));
    expect(executeQuery).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('telemetry-preview-json')).toHaveTextContent('"schema_version": 1');
    expect(screen.getByText(/Enabled — last sent/i)).toBeInTheDocument();
  });

  it('disables toggle and preview button for non-operators', () => {
    const { client, executeQuery } = makeMockClient();
    render(
      <Provider value={client}>
        <TelemetryPanel
          enabled={true}
          envDisabled={false}
          lastSentAt={null}
          isEditing={true}
          disabled={true}
          onChange={vi.fn()}
        />
      </Provider>,
    );

    expect(screen.getByTestId('telemetry-enabled-checkbox')).toBeDisabled();
    const previewBtn = screen.getByTestId('telemetry-preview-btn');
    expect(previewBtn).toBeDisabled();
    fireEvent.click(previewBtn);
    expect(executeQuery).not.toHaveBeenCalled();
  });
});
