import { lazy, Suspense } from 'react';
import { BarChart3 } from 'lucide-react';
import { getErrorMessage } from '../../services/api';
import { formatDate } from '../../utils/format';
import { EmptyState, ErrorState, LoadingState } from '../Shared/StateMessage';
import './ClaimsChart.css';

// Recharts is only needed to draw the bars, so it loads in a chunk of its own,
// and only once there are claims to plot.
const ClaimsChartPlot = lazy(() => import('./ClaimsChartPlot'));

function TrendChart({ points, days }) {
  return (
    <>
      {/* The plot box's min-height is the chart's 240px, so the card keeps its size while the chart loads. */}
      <div className="claims-chart-plot">
        <Suspense fallback={<LoadingState label="Loading claims trend…" />}>
          <ClaimsChartPlot points={points} days={days} />
        </Suspense>
      </div>
      <table className="visually-hidden">
        <caption>Claims received per day</caption>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">Claims</th>
          </tr>
        </thead>
        <tbody>
          {points.map((point) => (
            <tr key={point.date}>
              <td>{point.label}</td>
              <td>{point.count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

export default function ClaimsChart({ data, error, onRetry, days }) {
  const points = Array.isArray(data)
    ? data.map((day) => ({
        date: day.date,
        tick: formatDate(day.date, { month: 'short', day: 'numeric' }),
        label: formatDate(day.date, { weekday: 'short', month: 'short', day: 'numeric' }),
        count: day.count ?? 0,
      }))
    : [];
  const total = points.reduce((sum, point) => sum + point.count, 0);

  let body;
  if (error) {
    body = <ErrorState title="Couldn't load the claims trend" message={getErrorMessage(error)} onRetry={onRetry} />;
  } else if (!data) {
    body = <LoadingState label="Loading claims trend…" />;
  } else if (total === 0) {
    body = (
      <EmptyState icon={BarChart3} title={`No claims in the last ${days} days`}>
        Claims appear here once documents are extracted.
      </EmptyState>
    );
  } else {
    body = <TrendChart points={points} days={days} />;
  }

  return (
    <section className="claims-chart" id="claims-trend-chart" aria-labelledby="claims-chart-title">
      <div className="section-head">
        <h2 id="claims-chart-title">Claims received per day</h2>
        <p>
          {data && total > 0
            ? `${total.toLocaleString('en-US')} in the last ${days} days`
            : `Last ${days} days`}
        </p>
      </div>
      {body}
    </section>
  );
}
