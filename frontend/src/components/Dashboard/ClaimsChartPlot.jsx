import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

const AXIS_TICK = { fill: '#545b68', fontSize: 12 };

function ChartTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  const point = payload[0].payload;
  return (
    <div className="chart-tooltip">
      <p className="chart-tooltip-value">{point.count === 1 ? '1 claim' : `${point.count} claims`}</p>
      <p className="chart-tooltip-label">{point.label}</p>
    </div>
  );
}

/** The Recharts bar chart of claims per day. ClaimsChart loads this module lazily. */
export default function ClaimsChartPlot({ points, days }) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <BarChart
        data={points}
        margin={{ top: 8, right: 0, left: 0, bottom: 0 }}
        barCategoryGap="22%"
        title={`Claims received per day over the last ${days} days`}
      >
        <CartesianGrid vertical={false} stroke="#cdd1d8" />
        <XAxis
          dataKey="tick"
          tick={AXIS_TICK}
          tickLine={false}
          axisLine={{ stroke: '#7a818d' }}
          interval="preserveStartEnd"
          minTickGap={24}
        />
        <YAxis tick={AXIS_TICK} axisLine={false} tickLine={false} allowDecimals={false} width={32} />
        <Tooltip content={<ChartTooltip />} cursor={{ fill: '#e6eaf0' }} isAnimationActive={false} />
        <Bar dataKey="count" className="claims-chart-bar" maxBarSize={20} radius={[3, 3, 0, 0]} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}
