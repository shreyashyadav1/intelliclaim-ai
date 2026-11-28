import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ClaimsChart from './ClaimsChart';

// Recharts can't measure anything in jsdom, so a stub stands in for the lazy plot.
vi.mock('./ClaimsChartPlot', () => ({
  default: ({ points, days }) => `Bar chart of ${points.length} days, last ${days}`,
}));

const trend = [
  { date: '2026-06-01', count: 2 },
  { date: '2026-06-02', count: 0 },
  { date: '2026-06-03', count: 1 },
];

describe('ClaimsChart', () => {
  it('loads the plot lazily inside the plot box, with the data table ready first', async () => {
    const { container } = render(<ClaimsChart data={trend} days={3} />);
    const plotBox = container.querySelector('.claims-chart-plot');

    // The placeholder fills the box the chart will fill, so nothing moves when it arrives.
    expect(within(plotBox).getByRole('status')).toHaveTextContent('Loading claims trend…');
    // The text alternative doesn't wait for Recharts.
    const table = screen.getByRole('table', { name: 'Claims received per day' });
    expect(within(table).getAllByRole('row')).toHaveLength(4); // header and 3 days

    expect(await within(plotBox).findByText('Bar chart of 3 days, last 3')).toBeInTheDocument();
    expect(within(plotBox).queryByRole('status')).not.toBeInTheDocument();
    expect(screen.getByText('3 in the last 3 days')).toBeInTheDocument();
  });
});
