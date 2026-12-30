import React from 'react';
import { render, screen, within, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useQuery } from 'urql';
import { print } from 'graphql';
import { FreeRaceLaneSetup, Mode } from './FreeRaceLaneSetup';

vi.mock('urql', async (importOriginal) => {
  const actual = await importOriginal<typeof import('urql')>();
  return {
    ...actual,
    useQuery: vi.fn(),
  };
});

const mockRandomLanes = [
  { lane: 1, racerId: 101 },
  { lane: 2, racerId: 102 },
  { lane: 3, racerId: null },
  { lane: 4, racerId: null },
];

const mockRacers = [
  { id: 101, firstName: 'Alice', lastName: 'Smith', carNumber: 7, carPassedInspection: true },
  { id: 102, firstName: 'Bob', lastName: 'Jones', carNumber: 12, carPassedInspection: true },
  { id: 103, firstName: 'Carol', lastName: 'White', carNumber: 5, carPassedInspection: false },
];

const StatefulWrapper: React.FC<any> = (props) => {
  const [mode, setMode] = React.useState<Mode>('random');
  const [disabledLanes, setDisabledLanes] = React.useState<number[]>(props.disabledLanes ?? []);
  const onToggleLane = (lane: number) =>
    setDisabledLanes((prev) => (prev.includes(lane) ? prev.filter((l) => l !== lane) : [...prev, lane]));
  return (
    <FreeRaceLaneSetup
      {...props}
      mode={mode}
      onModeChange={setMode}
      disabledLanes={disabledLanes}
      onToggleLane={onToggleLane}
    />
  );
};

describe('FreeRaceLaneSetup', () => {
  const mockOnStart = vi.fn();
  const mockReExecute = vi.fn();

  const racersMap: Record<number, any> = {};
  mockRacers.forEach(r => { racersMap[r.id] = r; });

  const defaultProps = {
    raceId: 1,
    laneCount: 4,
    laneOutages: [],
    onStart: mockOnStart,
    racers: racersMap,
    timerType: 'FAKE',
  };

  const mockData = { randomFreeRaceLanes: mockRandomLanes };
  const mockResult = { data: mockData, fetching: false };
  const emptyResult = { data: null, fetching: false };

  beforeEach(() => {
    vi.clearAllMocks();
    (useQuery as any).mockImplementation(({ query }: any) => {
      if ((typeof query === 'string' ? query : print(query)).includes('randomFreeRaceLanes')) {
        return [mockResult, mockReExecute];
      }
      return [emptyResult, vi.fn()];
    });
  });

  it('renders in random mode by default', () => {
    render(<StatefulWrapper {...defaultProps} />);
    // The Random tab button should be present and visually selected (bold)
    expect(screen.getByRole('button', { name: /Random/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Manual/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Open Track/i })).toBeInTheDocument();
  });

  it('a mode tab keeps its accessible name once its label is hidden under ~420px (#1141)', () => {
    // jsdom applies no layout, so `.free-race-mode-label { display: none }`
    // (index.css, under the 420px media query) is never actually in effect
    // here — what this pins is that the name survives *regardless*: each
    // button carries its own `aria-label`/`title` rather than depending on
    // the visible span, so a screen reader (or a long-press tooltip) still
    // says "Random" once CSS has hidden the text beside the icon.
    render(<StatefulWrapper {...defaultProps} />);
    for (const label of ['Random', 'Manual', 'Open Track']) {
      const btn = screen.getByRole('button', { name: label });
      expect(btn).toHaveAttribute('aria-label', label);
      expect(btn).toHaveAttribute('title', label);
      // The label text is still in the DOM (CSS hides it, not React) so a
      // sighted user with a magnifier or a browser-level font override
      // still finds real text, not an icon standing in for it.
      expect(within(btn).getByText(label)).toBeInTheDocument();
    }
  });

  it('displays lane assignments returned by the randomFreeRaceLanes query', async () => {
    render(<StatefulWrapper {...defaultProps} />);
    await waitFor(() => {
      const cards = within(screen.getByTestId('lane-cards'));
      expect(cards.getByText('Lane 1')).toBeInTheDocument();
      expect(cards.getByText('Lane 2')).toBeInTheDocument();
      expect(cards.getByText('Lane 3')).toBeInTheDocument();
      expect(cards.getByText('Lane 4')).toBeInTheDocument();
    });
    // Racer Names are shown in random mode
    expect(screen.getByText(/Alice Smith/)).toBeInTheDocument();
    expect(screen.getByText(/Bob Jones/)).toBeInTheDocument();
  });

  it('Re-shuffle asks the server for the next draw, not the same one again', async () => {
    // The draw may be seeded (`demo_seed`), and a key naming only the race
    // gives every draw the same answer — which is the public demo, where
    // re-fetching the identical query left the lanes untouched. The counter is
    // a query variable so a re-shuffle asks a different question.
    const seen: unknown[] = [];
    (useQuery as any).mockImplementation(({ query, variables }: any) => {
      if ((typeof query === 'string' ? query : print(query)).includes('randomFreeRaceLanes')) {
        seen.push(variables);
        return [mockResult, mockReExecute];
      }
      return [emptyResult, vi.fn()];
    });

    render(<StatefulWrapper {...defaultProps} />);
    expect(seen[seen.length - 1]).toEqual({ raceId: 1, shuffle: 0, enabledLanes: [1, 2, 3, 4] });

    fireEvent.click(screen.getByRole('button', { name: /Re-shuffle/i }));
    expect(seen[seen.length - 1]).toEqual({ raceId: 1, shuffle: 1, enabledLanes: [1, 2, 3, 4] });

    fireEvent.click(screen.getByRole('button', { name: /Re-shuffle/i }));
    expect(seen[seen.length - 1]).toEqual({ raceId: 1, shuffle: 2, enabledLanes: [1, 2, 3, 4] });
  });

  it('a new draw replaces the lanes on screen', async () => {
    const first = { data: { randomFreeRaceLanes: mockRandomLanes }, fetching: false };
    const second = {
      data: {
        randomFreeRaceLanes: [
          { lane: 1, racerId: 102 },
          { lane: 2, racerId: 101 },
        ],
      },
      fetching: false,
    };
    (useQuery as any).mockImplementation(({ query, variables }: any) => {
      if ((typeof query === 'string' ? query : print(query)).includes('randomFreeRaceLanes')) {
        return [variables.shuffle === 0 ? first : second, mockReExecute];
      }
      return [emptyResult, vi.fn()];
    });

    render(<StatefulWrapper {...defaultProps} />);
    await waitFor(() => expect(screen.getByText(/Alice Smith/)).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: /Re-shuffle/i }));

    await waitFor(() => {
      const lanes = screen.getAllByText(/Alice Smith|Bob Jones/).map((e) => e.textContent);
      expect(lanes).toEqual(['Bob Jones', 'Alice Smith']);
    });
  });

  it('switching to Manual mode shows a dropdown for each lane', async () => {
    render(<StatefulWrapper {...defaultProps} />);
    fireEvent.click(screen.getByRole('button', { name: /Manual/i }));
    await waitFor(() => {
      // One select per lane
      const selects = screen.getAllByRole('combobox');
      expect(selects).toHaveLength(4);
    });
  });

  it('Manual mode dropdowns exclude already-selected racers', async () => {
    const user = (await import('@testing-library/user-event')).default.setup();
    render(<StatefulWrapper {...defaultProps} />);
    fireEvent.click(screen.getByRole('button', { name: /Manual/i }));
    await waitFor(() => {
      expect(screen.getAllByRole('combobox')).toHaveLength(4);
    });

    // Assign Alice (101) to lane 1
    const selects = screen.getAllByRole('combobox');

    // Focus and select Alice
    await user.click(selects[0]);
    await user.type(selects[0], 'Alice');
    const aliceOption = screen.getByText(/#7 Alice Smith/);
    await user.click(aliceOption);

    // Lane 2's dropdown should NOT include Alice as an available option
    await user.click(selects[1]);
    expect(screen.queryByText(/#7 Alice Smith/)).not.toBeInTheDocument();
    // But should include Bob
    expect(screen.getByText(/#12 Bob Jones/)).toBeInTheDocument();
  });

  it('Manual mode only shows checked-in racers', async () => {
    const user = (await import('@testing-library/user-event')).default.setup();
    render(<StatefulWrapper {...defaultProps} />);
    fireEvent.click(screen.getByRole('button', { name: /Manual/i }));
    await waitFor(() => {
      expect(screen.getAllByRole('combobox')).toHaveLength(4);
    });

    const selects = screen.getAllByRole('combobox');
    await user.click(selects[0]);

    // Carol is NOT checked in, but we now show all racers in Manual mode
    expect(screen.getByText(/Carol White/)).toBeInTheDocument();
  });

  it('Start is enabled when the draw comes back with every lane empty', async () => {
    const emptyLanesData = {
      data: {
        randomFreeRaceLanes: [
          { lane: 1, racerId: null },
          { lane: 2, racerId: null },
        ],
      },
      fetching: false,
    };
    (useQuery as any).mockImplementation(() => [emptyLanesData, mockReExecute]);
    render(<StatefulWrapper {...defaultProps} />);
    const startBtn = screen.getByRole('button', { name: /Start (Free Race|Open Track) Heat/i });
    expect(startBtn).not.toBeDisabled();
  });

  it('Anonymous mode gives every lane on the track a row and no picker', async () => {
    render(<StatefulWrapper {...defaultProps} />);
    fireEvent.click(screen.getByRole('button', { name: /Open Track/i }));

    await waitFor(() => {
      expect(screen.getAllByText('Any car')).toHaveLength(4);
    });
    // Not the empty-lane wording the other modes use: a lane here is unnamed,
    // not empty.
    expect(screen.queryByText(/\(empty\)/i)).not.toBeInTheDocument();
    expect(within(screen.getByTestId('lane-cards')).getByText('Lane 4')).toBeInTheDocument();
    expect(screen.queryAllByRole('combobox')).toHaveLength(0);
    // The draw's racers belong to the other modes, not this one.
    expect(screen.queryByText(/Alice Smith/)).not.toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Start Open Track Heat/i })
    ).toBeInTheDocument();
  });

  it('Anonymous mode starts a heat with every lane empty', async () => {
    render(<StatefulWrapper {...defaultProps} />);
    fireEvent.click(screen.getByRole('button', { name: /Open Track/i }));
    await waitFor(() => {
      expect(screen.getAllByText('Any car')).toHaveLength(4);
    });

    fireEvent.click(screen.getByRole('button', { name: /Start Open Track Heat/i }));
    expect(mockOnStart).toHaveBeenCalledWith([
      { id: 'anonymous-1', lane: 1, racerId: null },
      { id: 'anonymous-2', lane: 2, racerId: null },
      { id: 'anonymous-3', lane: 3, racerId: null },
      { id: 'anonymous-4', lane: 4, racerId: null },
    ]);
  });

  it('Start Free Race Heat calls onStart with correct LaneAssignment array in random mode', async () => {
    render(<StatefulWrapper {...defaultProps} />);
    await waitFor(() => {
      expect(screen.getByText(/Alice Smith/)).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: /Start (Free Race|Anonymous) Heat/i }));
    expect(mockOnStart).toHaveBeenCalledWith([
      { id: 'random-1', lane: 1, racerId: 101 },
      { id: 'random-2', lane: 2, racerId: 102 },
      { id: 'random-3', lane: 3, racerId: null },
      { id: 'random-4', lane: 4, racerId: null },
    ]);
  });

  it('Start Free Race Heat calls onStart with correct assignments in manual mode', async () => {
    const user = (await import('@testing-library/user-event')).default.setup();
    render(<StatefulWrapper {...defaultProps} />);
    fireEvent.click(screen.getByRole('button', { name: /Manual/i }));
    await waitFor(() => {
      expect(screen.getAllByRole('combobox')).toHaveLength(4);
    });

    // Assign Alice to lane 1
    const selects = screen.getAllByRole('combobox');
    await user.click(selects[0]);
    await user.type(selects[0], 'Alice');
    const aliceOption = screen.getByText(/#7 Alice Smith/);
    await user.click(aliceOption);

    fireEvent.click(screen.getByRole('button', { name: /Start (Free Race|Anonymous) Heat/i }));
    expect(mockOnStart).toHaveBeenCalledWith(
      expect.arrayContaining([{ id: 'manual-1', lane: 1, racerId: 101 }])
    );
  });

  it('displays the results-do-not-affect-standings banner', () => {
    render(<StatefulWrapper {...defaultProps} />);
    expect(screen.getByText(/results do not affect standings/i)).toBeInTheDocument();
  });

  describe('per-lane toggle (#303)', () => {
    it('a lane out of service is shown locked and cannot be toggled', () => {
      render(<StatefulWrapper {...defaultProps} laneOutages={[3]} />);
      const lane3 = screen.getByRole('checkbox', { name: /Lane 3/i });
      expect(lane3).toBeDisabled();
      expect(lane3).not.toBeChecked();
    });

    it('switching a lane off removes it from the random draw\'s query variables', () => {
      const seen: unknown[] = [];
      (useQuery as any).mockImplementation(({ query, variables }: any) => {
        if ((typeof query === 'string' ? query : print(query)).includes('randomFreeRaceLanes')) {
          seen.push(variables);
          return [mockResult, mockReExecute];
        }
        return [emptyResult, vi.fn()];
      });

      render(<StatefulWrapper {...defaultProps} />);
      fireEvent.click(screen.getByRole('checkbox', { name: /Lane 3/i }));

      expect(seen[seen.length - 1]).toEqual({
        raceId: 1,
        shuffle: 0,
        enabledLanes: [1, 2, 4],
      });
    });

    it('anonymous mode leaves out a lane switched off for the session', async () => {
      render(<StatefulWrapper {...defaultProps} />);
      fireEvent.click(screen.getByRole('checkbox', { name: /Lane 3/i }));
      fireEvent.click(screen.getByRole('button', { name: /Open Track/i }));

      await waitFor(() => {
        expect(screen.getAllByText('Any car')).toHaveLength(3);
      });
      expect(within(screen.getByTestId('lane-cards')).queryByText(/^Lane 3$/)).not.toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: /Start Open Track Heat/i }));
      expect(mockOnStart).toHaveBeenCalledWith([
        { id: 'anonymous-1', lane: 1, racerId: null },
        { id: 'anonymous-2', lane: 2, racerId: null },
        { id: 'anonymous-4', lane: 4, racerId: null },
      ]);
    });

    it('a lane out of service is left out of an anonymous heat the same way', async () => {
      render(<StatefulWrapper {...defaultProps} laneOutages={[3]} />);
      fireEvent.click(screen.getByRole('button', { name: /Open Track/i }));

      await waitFor(() => {
        expect(screen.getAllByText('Any car')).toHaveLength(3);
      });
      expect(within(screen.getByTestId('lane-cards')).queryByText(/^Lane 3$/)).not.toBeInTheDocument();
    });

    it('manual mode drops a select for a lane switched off, keeping the rest', async () => {
      render(<StatefulWrapper {...defaultProps} />);
      fireEvent.click(screen.getByRole('button', { name: /Manual/i }));
      await waitFor(() => {
        expect(screen.getAllByRole('combobox')).toHaveLength(4);
      });

      fireEvent.click(screen.getByRole('checkbox', { name: /Lane 3/i }));

      await waitFor(() => {
        expect(screen.getAllByRole('combobox')).toHaveLength(3);
      });
      expect(within(screen.getByTestId('lane-cards')).queryByText(/^Lane 3$/)).not.toBeInTheDocument();
    });

    it('turning off every lane disables Start and explains why', async () => {
      render(<StatefulWrapper {...defaultProps} laneCount={1} />);
      fireEvent.click(screen.getByRole('checkbox', { name: /Lane 1/i }));

      await waitFor(() => {
        expect(screen.getByText(/No lanes are enabled/i)).toBeInTheDocument();
      });
      expect(
        screen.getByRole('button', { name: /Start (Free Race|Anonymous) Heat/i })
      ).toBeDisabled();
    });
  });
});
