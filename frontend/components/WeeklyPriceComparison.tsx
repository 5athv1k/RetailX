import { formatDemandUnits } from '../lib/businessDecisions';
import { fmt } from '../lib/currency';

type Scenario = {
  forecast_days: { date: string }[];
  currency?: string;
  current_price: number;
  price: number;
  base_demand: number;
  expected_demand: number;
  base_revenue: number;
  expected_revenue: number;
  base_margin: number;
  expected_margin: number;
};

export default function WeeklyPriceComparison({ scenario }: { scenario: Scenario }) {
  const money = (value: number) => fmt(value, { currency: scenario.currency });
  const rows = [
    ['Shelf price', money(scenario.current_price), money(scenario.price)],
    ['Expected units', formatDemandUnits(scenario.base_demand), formatDemandUnits(scenario.expected_demand)],
    ['Projected revenue', money(scenario.base_revenue), money(scenario.expected_revenue)],
    ['Projected gross profit', money(scenario.base_margin), money(scenario.expected_margin)],
  ];
  return (
    <table className="w-full text-xs text-[var(--text-secondary)]">
      <caption className="text-left font-semibold pb-2">
        7-day price comparison · {scenario.forecast_days[0]?.date} to {scenario.forecast_days.at(-1)?.date}
      </caption>
      <thead>
        <tr><th scope="col" className="text-left">Metric</th><th scope="col" className="text-right">Current</th><th scope="col" className="text-right">Proposed</th></tr>
      </thead>
      <tbody>
        {rows.map(([label, current, proposed]) => (
          <tr key={label} className="border-t border-[var(--border-subtle)]">
            <th scope="row" className="py-2 text-left font-medium">{label}</th>
            <td className="text-right">{current}</td>
            <td className="text-right font-semibold text-[var(--text-primary)]">{proposed}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
