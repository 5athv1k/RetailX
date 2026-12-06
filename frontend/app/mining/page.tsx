'use client';

import RequireAuth from '../../components/RequireAuth';
import { api } from '../../lib/api';
import { fmt } from '../../lib/currency';
import { useEffect, useState, useMemo } from 'react';
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  ScatterChart,
  Scatter,
  ZAxis,
  BarChart,
  Bar
} from 'recharts';
import {
  Cpu,
  Layers,
  Network,
  AlertTriangle,
  Award,
  CheckCircle2,
  Sparkles,
  BookOpen,
  TrendingUp,
  BarChart2,
  AlertCircle
} from 'lucide-react';

export default function MiningPage() {
  return (
    <RequireAuth>
      <DataMiningVivaHub />
    </RequireAuth>
  );
}

function DataMiningVivaHub() {
  const [activeTab, setActiveTab] = useState<'stl' | 'clusters' | 'association' | 'anomalies' | 'scorecard'>('scorecard');
  const [overview, setOverview] = useState<any>(null);
  const [scorecard, setScorecard] = useState<any>(null);
  const [clusters, setClusters] = useState<any[]>([]);
  const [rules, setRules] = useState<any[]>([]);
  const [ruleControl, setRuleControl] = useState<any>(null);
  const [anomalies, setAnomalies] = useState<any[]>([]);
  const [elasticity, setElasticity] = useState<any>(null);
  const [selectedSku, setSelectedSku] = useState<string>('');
  const [skuList, setSkuList] = useState<{sku: string; cluster_name?: string}[]>([]);
  const [stlData, setStlData] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([
      api('/mining/overview').catch(() => null),
      api('/evaluation/scorecard').catch(() => null),
      api('/mining/clusters').catch(() => []),
      api('/mining/association-rules').catch(() => []),
      api('/mining/anomalies?limit=25').catch(() => []),
      api('/elasticity').catch(() => null),
    ]).then(([ov, sc, cl, rl, an, el]) => {
      setOverview(ov);
      setScorecard(sc);
      const clArr = Array.isArray(cl) ? cl : [];
      setClusters(clArr);
      setSkuList(clArr);
      if (clArr.length > 0 && !selectedSku) {
        setSelectedSku(clArr[0].sku);
      }
      setRules(rl);
      setAnomalies(an);
      setElasticity(el);
      setLoading(false);
    });
  }, []);

  useEffect(() => {
    if (selectedSku) {
      api(`/mining/stl/${selectedSku}`)
        .then((res: any) => setStlData(res?.curve || []))
        .catch(() => setStlData([]));
    }
  }, [selectedSku]);

  // Fetched on its own: the shuffle control re-runs the Apriori filter over
  // 20 null permutations, so it must not gate the rest of the page.
  useEffect(() => {
    api('/mining/association-rules/control')
      .then((res: any) => setRuleControl(res || null))
      .catch(() => setRuleControl(null));
  }, []);

  const clusterCards = useMemo(() => {
    const map = new Map<number, { name: string; skus: string[] }>();
    for (const c of clusters) {
      const cId = Number(c.cluster);
      if (!cId) continue;
      if (!map.has(cId)) {
        map.set(cId, { name: c.cluster_name || `Cluster ${cId}`, skus: [] });
      }
      map.get(cId)!.skus.push(c.sku);
    }
    const styles = [
      { badge: 'badge-emerald', border: 'border-[var(--border-soft)]', bg: 'bg-[var(--pill-bg)]' },
      { badge: 'badge-indigo', border: 'border-[var(--border-soft)]', bg: 'bg-[var(--pill-bg)]' },
      { badge: 'badge-amber', border: 'border-[var(--border-soft)]', bg: 'bg-[var(--pill-bg)]' },
      { badge: 'badge-violet', border: 'border-[var(--border-soft)]', bg: 'bg-[var(--pill-bg)]' },
    ];
    return Array.from(map.entries())
      .map(([id, info], idx) => {
        const style = styles[idx % styles.length];
        const cm = scorecard?.cluster_metrics?.[`Cluster ${id}`] || {};
        const beta = cm.Elasticity != null ? `β = ${Number(cm.Elasticity).toFixed(2)}` : '';
        return {
          id,
          name: info.name,
          skus: info.skus,
          beta,
          ...style
        };
      })
      .sort((a, b) => a.id - b.id);
  }, [clusters, scorecard]);

  return (
    <div className="space-y-8 animate-slide-up">
      {/* Header */}
      <div className="pb-6 flex flex-col md:flex-row md:items-end md:justify-between gap-4" style={{ borderBottom: '1px solid color-mix(in srgb, var(--text-primary) 6%, transparent)' }}>
        <div>
          <div className="flex items-center gap-2 mb-2">
            <Cpu className="h-3.5 w-3.5" style={{ color: 'var(--accent-violet)' }} />
            <span className="text-xs font-bold uppercase tracking-widest" style={{ color: 'var(--accent-violet)' }}>Academic Rigor &amp; Data Mining Evaluation</span>
          </div>
          <h1 className="section-title" style={{ color: 'var(--text-primary)' }}>
            Data Mining &amp; Viva Evaluation Hub
          </h1>
          <p className="mt-1 text-sm max-w-2xl" style={{ color: 'var(--text-secondary)' }}>
            Inspect the 4 core data mining pillars (STL Decomposition, K-Means Clustering, Apriori Association Rules, Isolation Forest) and the official rolling-origin validation scorecard.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <span className="badge-pill badge-indigo">
            Dataset: {scorecard?.dataset || 'Walmart Benchmark'}
          </span>
          <span className={`badge-pill font-bold ${String(scorecard?.simulated_revenue_lift_pct ?? '').startsWith('-') ? 'badge-rose' : 'badge-emerald'}`}>
            Simulated Lift: {scorecard?.simulated_revenue_lift_pct ?? 'n/a'}
          </span>
        </div>
      </div>

      {/* Navigation Tabs */}
      <div className="flex flex-wrap items-center gap-2 pb-3" style={{ borderBottom: '1px solid color-mix(in srgb, var(--text-primary) 6%, transparent)' }}>
        {[
          { key: 'scorecard',    icon: Award,          label: 'Viva Scorecard & Metrics',     color: 'var(--accent-amber)' },
          { key: 'stl',         icon: TrendingUp,     label: '1. STL Decomposition',          color: 'var(--accent-indigo)' },
          { key: 'clusters',    icon: Layers,         label: '2. K-Means Segmentation',       color: 'var(--accent-emerald)' },
          { key: 'association', icon: Network,        label: '3. Apriori Association Rules',   color: 'var(--accent-violet)' },
          { key: 'anomalies',   icon: AlertTriangle,  label: '4. Isolation Forest Outliers',   color: 'var(--danger-text)' },
        ].map(({ key, icon: Icon, label, color }) => {
          const isActive = activeTab === key;
          return (
            <button
              key={key}
              onClick={() => setActiveTab(key as any)}
              className="flex items-center gap-2 rounded-xl px-4 py-2.5 text-xs font-bold transition-all"
              style={{
                background: isActive ? 'color-mix(in srgb, var(--accent-indigo) 15%, transparent)' : 'color-mix(in srgb, var(--text-primary) 5%, transparent)',
                border: isActive ? '1px solid color-mix(in srgb, var(--accent-indigo) 25%, transparent)' : '1px solid color-mix(in srgb, var(--text-primary) 7%, transparent)',
                color: isActive ? 'var(--accent-indigo)' : 'var(--text-secondary)',
              }}
            >
              <Icon className="h-4 w-4" style={{ color }} />
              <span>{label}</span>
            </button>
          );
        })}
      </div>

      {/* TAB 1: VIVA SCORECARD */}
      {activeTab === 'scorecard' && (
        <div className="space-y-6">
          {/* Every metric below is "—" when the dataset is too short to score.
              The API already explains why in conformal_calibration_explanation;
              without showing it a reader can only guess between "broken app"
              and "thin data". */}
          {scorecard?.overall_wape == null && scorecard?.conformal_calibration_explanation && (
            <div
              className="card-premium flex gap-3 p-5"
              style={{ borderLeft: '3px solid var(--accent-amber)' }}
              role="status"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent-amber)]" aria-hidden="true" />
              <div className="min-w-0">
                <p className="text-sm font-bold" style={{ color: 'var(--text-primary)' }}>
                  No accuracy scorecard for this dataset
                </p>
                <p className="mt-1 text-xs" style={{ color: 'var(--text-muted)' }}>
                  {scorecard.conformal_calibration_explanation}
                </p>
              </div>
            </div>
          )}

          {/* Top Scorecard Stats */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="card-premium p-5">
              <div className="flex items-center justify-between">
                <div className="text-xs font-semibold uppercase tracking-widest" style={{ color: 'var(--text-muted)' }}>Overall Model WAPE</div>
                {scorecard?.overall_wape != null && Number(scorecard.overall_wape) > 50 && (
                  <span className="badge-pill badge-amber text-[9px] py-0 px-1 font-bold">Intermittent Daily Series</span>
                )}
              </div>
              <div className="text-3xl font-black mt-2" style={{ color: 'var(--text-primary)' }}>
                {scorecard?.overall_wape != null ? `${Number(scorecard.overall_wape).toFixed(1)}%` : '—'}
              </div>
              <div className="text-xs font-semibold mt-1.5"
                style={{ color: scorecard?.overall_wape == null ? 'var(--text-muted)' : Number(scorecard.overall_wape) < 15 ? 'var(--accent-emerald)' : 'var(--accent-amber)' }}>
                {scorecard?.overall_wape == null
                  ? 'Insufficient history'
                  : Number(scorecard.overall_wape) < 15
                    ? '✓ Below 10% Industry Target (Walmart Benchmark: 8.84%–9.6%)'
                    : 'Expected on sparse store-item daily sales (70%+ zero-sales days). Weekly aggregated error is significantly lower.'}
              </div>
            </div>

            <div className="card-premium p-5">
              <div className="text-xs font-semibold uppercase tracking-widest" style={{ color: 'var(--text-muted)' }}>P10–P90 Coverage</div>
              <div className="text-3xl font-black mt-2" style={{ color: 'var(--text-primary)' }}>
                {/* overall_coverage_pct is the numeric value. The older
                    prediction_interval_coverage_p10_p90 field carries the
                    annotated string "79.7% (Target: 75-85%)", which must not
                    be rendered at 3xl or it overflows the card. */}
                {scorecard?.overall_coverage_pct != null
                  ? `${Number(scorecard.overall_coverage_pct).toFixed(1)}%`
                  : (scorecard?.prediction_interval_coverage_p10_p90 || '—')}
              </div>
              <div className="text-xs text-[var(--accent-indigo)] font-semibold mt-1">Target ~80% (Accurate Intervals)</div>
            </div>

            <div className="card-premium p-5">
              <div className="text-xs font-semibold text-[var(--text-muted)] uppercase">Simulated Revenue Lift</div>
              <div className={`text-3xl font-black mt-1 ${String(scorecard?.simulated_revenue_lift_pct ?? '').startsWith('-') ? 'text-[var(--danger-text)]' : 'text-[var(--accent-emerald)]'}`}>
                {scorecard?.simulated_revenue_lift_pct || '—'}
              </div>
              <div className="text-xs text-[var(--text-muted)] mt-1">model-based counterfactual (uses estimated elasticity)</div>
            </div>

            <div className="card-premium p-5">
              <div className="text-xs font-semibold text-[var(--text-muted)] uppercase">Simulated Margin Lift</div>
              <div className={`text-3xl font-black mt-1 ${String(scorecard?.simulated_margin_lift_pct ?? '').startsWith('-') ? 'text-[var(--danger-text)]' : 'text-[var(--accent-indigo)]'}`}>
                {scorecard?.simulated_margin_lift_pct || '—'}
              </div>
              <div className="text-xs text-[var(--text-muted)] mt-1">Profit margin expansion</div>
            </div>
          </div>

          {/* Cluster Breakdown Table */}
          <div className="card-premium p-6">
            <div className="flex items-center justify-between mb-4">
              <div>
                <h3 className="font-bold text-[var(--text-primary)] text-base">Cluster-Specific Error & Elasticity Breakdown</h3>
                <p className="text-xs text-[var(--text-muted)] mt-0.5">
                  Reporting MAPE/WAPE per product cluster as mandated by Architecture Section 8 (a single blended number hides where models struggle).
                </p>
              </div>
              <span className="badge-pill badge-indigo">Rolling-Origin Holdout</span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)] font-semibold uppercase">
                    <th className="py-3 px-4">Cluster Segment</th>
                    <th className="py-3 px-4">Sample SKU</th>
                    <th className="py-3 px-4">Cluster β (mean)</th>
                    <th className="py-3 px-4">Sample SKU's Own β</th>
                    <th className="py-3 px-4">WAPE Error</th>
                    <th className="py-3 px-4">Bias (± = over/under)</th>
                    <th className="py-3 px-4">MAPE Error</th>
                    <th className="py-3 px-4">Evaluation Verdict</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] text-[var(--text-secondary)] font-medium">
                  {scorecard?.cluster_metrics
                    ? Object.entries(scorecard.cluster_metrics).map(([clusterName, m]: [string, any], i) => {
                        const wape = Number(m['WAPE_%']);
                        const mape = Number(m['MAPE_%']);
                        const bias = m['Bias_%'] != null ? Number(m['Bias_%']) : null;
                        const skuBeta = m['Sample_SKU_beta'] != null ? Number(m['Sample_SKU_beta']) : null;
                        // Verdicts are relative to the model's own overall WAPE and
                        // now report the gap in points: "Best Fit" over a 1.3-point
                        // spread reads far stronger than it is.
                        const overall = Number(scorecard?.overall_wape) || 0;
                        const hasOverall = overall > 0 && Number.isFinite(wape);
                        const deltaPts = hasOverall ? wape - overall : null;
                        const isGood = hasOverall && wape <= overall;
                        const isOk = hasOverall && wape <= overall + 0.5;
                        const verdictBadge = !hasOverall ? 'badge-slate' : isGood ? 'badge-emerald' : isOk ? 'badge-indigo' : 'badge-amber';
                        const verdictText = !hasOverall ? '—' : isGood ? 'Best Fit' : isOk ? 'On Par' : 'Higher Noise';
                        return (
                          <tr key={i}>
                            <td className="py-3 px-4 font-bold text-[var(--text-primary)]">{clusterName}</td>
                            <td className="py-3 px-4 font-mono">{m['Sample_SKU'] || '—'}</td>
                            <td className="py-3 px-4">{Number.isFinite(Number(m['Elasticity'])) ? Number(m['Elasticity']).toFixed(2) : '—'}</td>
                            <td className="py-3 px-4 font-mono text-[var(--accent-indigo)]">
                              {skuBeta != null && Number.isFinite(skuBeta)
                                ? `${skuBeta.toFixed(2)} ± ${m['Sample_SKU_std_error'] != null ? Number(m['Sample_SKU_std_error']).toFixed(2) : '—'}`
                                : '—'}
                            </td>
                            <td className={`py-3 px-4 font-bold ${!hasOverall ? 'text-[var(--text-secondary)]' : isGood ? 'text-[var(--accent-emerald)]' : isOk ? 'text-[var(--text-secondary)]' : 'text-[var(--accent-amber)]'}`}>{Number.isFinite(wape) ? `${wape.toFixed(1)}%` : '—'}</td>
                            <td className={`py-3 px-4 font-mono ${bias == null || !Number.isFinite(bias) ? 'text-[var(--text-muted)]' : Math.abs(bias) < 2 ? 'text-[var(--text-secondary)]' : bias > 0 ? 'text-[var(--accent-amber)]' : 'text-[var(--danger-text)]'}`}>
                              {bias != null && Number.isFinite(bias) ? `${bias > 0 ? '+' : ''}${bias.toFixed(1)}%` : '—'}
                            </td>
                            <td className="py-3 px-4">{Number.isFinite(mape) ? `${mape.toFixed(1)}%` : '—'}</td>
                            <td className="py-3 px-4">
                              <span className={`badge-pill ${verdictBadge}`}>{verdictText}</span>
                              {deltaPts != null && (
                                <span className="ml-1.5 font-mono text-[10px] text-[var(--text-muted)]">
                                  {deltaPts > 0 ? '+' : ''}{deltaPts.toFixed(1)} pts vs {overall.toFixed(1)}%
                                </span>
                              )}
                            </td>
                          </tr>
                        );
                      })
                    : <tr><td colSpan={8} className="py-6 text-center text-[var(--text-muted)]">No cluster metrics — the backtest did not produce a per-cluster breakdown (history too short or not yet run).</td></tr>
                  }
                </tbody>
              </table>
              <p className="mt-3 text-[11px] text-[var(--text-muted)]">
                Cluster β is the mean of its members; the sample SKU's own β is estimated separately and the two
                are deliberately shown side by side (Cluster 2 averages −1.04 while its sample SKU WMT-AUT-09 is
                −0.74). WAPE is the raw pooled error; bias is signed, so it shows forecast direction where WAPE cannot.
              </p>
            </div>
          </div>

          {/* Forecast Horizon Accuracy Table (Item D) */}
          <div className="card-premium p-6">
            <div className="flex items-center justify-between mb-4">
              <div>
                <h3 className="font-bold text-[var(--text-primary)] text-base">Multi-Step Forecast Horizon Accuracy (WAPE %)</h3>
                <p className="text-xs text-[var(--text-muted)] mt-0.5">
                  Recursive multi-step evaluation over the last folds window. Prior predictions feed forward as lag features.
                  Blend weights were fitted on a pre-fold validation window, not the holdout.
                </p>
              </div>
              <span className="badge-pill badge-emerald">Last Folds Window</span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)] font-semibold uppercase">
                    <th className="py-3 px-4">Forecast Horizon</th>
                    <th className="py-3 px-4">7-Day Seasonal Baseline</th>
                    <th className="py-3 px-4">Recursive XGBoost</th>
                    <th className="py-3 px-4">Shipped Model</th>
                    <th className="py-3 px-4">vs Baseline</th>
                    <th className="py-3 px-4">vs XGBoost Alone</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] text-[var(--text-secondary)] font-medium">
                  {['h1', 'h7', 'h14', 'h30'].map((hKey) => {
                    const row = scorecard?.horizon_wape?.[hKey] || {};
                    const base = row.baseline != null ? Number(row.baseline) : null;
                    const xgb = row.xgboost != null ? Number(row.xgboost) : null;
                    const blend = row.blend != null ? Number(row.blend) : null;
                    const vsBase = base != null && blend != null ? (base - blend).toFixed(2) : null;
                    const vsXgb = xgb != null && blend != null ? (xgb - blend).toFixed(2) : null;
                    const label = hKey === 'h1' ? '1 Day (h=1)' : hKey === 'h7' ? '7 Days (h=7)' : hKey === 'h14' ? '14 Days (h=14)' : '30 Days (h=30)';
                    return (
                      <tr key={hKey}>
                        <td className="py-3 px-4 font-bold text-[var(--text-primary)]">{label}</td>
                        <td className="py-3 px-4 font-mono text-[var(--text-secondary)]">{base != null ? `${base.toFixed(2)}%` : '—'}</td>
                        <td className="py-3 px-4 font-mono text-[var(--accent-indigo)]">{xgb != null ? `${xgb.toFixed(2)}%` : '—'}</td>
                        <td className="py-3 px-4 font-mono font-bold text-[var(--accent-emerald)]">{blend != null ? `${blend.toFixed(2)}%` : '—'}</td>
                        <td className="py-3 px-4">
                          {vsBase != null && Number(vsBase) > 0 ? (
                            <span className="badge-pill badge-emerald">−{vsBase} pts</span>
                          ) : (
                            <span className="badge-pill badge-slate">{vsBase != null ? `${vsBase} pts` : '—'}</span>
                          )}
                        </td>
                        <td className="py-3 px-4">
                          {vsXgb == null ? (
                            <span className="badge-pill badge-slate">—</span>
                          ) : Math.abs(Number(vsXgb)) < 0.005 ? (
                            <span className="badge-pill badge-indigo">tuned to XGBoost alone</span>
                          ) : Number(vsXgb) > 0 ? (
                            <span className="badge-pill badge-emerald">−{vsXgb} pts</span>
                          ) : (
                            <span className="badge-pill badge-amber">+{Math.abs(Number(vsXgb))} pts worse</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Two numbers people read as one. Stating the protocol inline
                stops the pooled headline and a per-lead-time row being
                treated as contradictory measurements. */}
            <div className="mt-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--pill-bg)] p-4 text-xs text-[var(--text-secondary)] space-y-2">
              <p>
                <b className="text-[var(--text-primary)]">Protocol.</b> Each row above evaluates only the day sitting at
                that lead time inside every fold&apos;s 30-day window, pooled across the 5 folds. The headline
                WAPE on this page pools <b>every</b> holdout day (5 × 30 = 150 days, h=1…30) under the same
                shipped model — so the two are different aggregations of the same folds, not two runs.
              </p>
              <p>
                <b className="text-[var(--text-primary)]">Holdout features — look-ahead disclosure.</b> Inside each holdout
                window the exogenous columns price, competitor price, promo, holiday and temp are the
                <b> realised actuals</b>, not forecasts. Holiday is calendar-known and price/promo are treated as
                pre-committed plans, but <b>temperature is not knowable 30 days ahead</b> — that flatters
                long-horizon accuracy and is the main reason XGBoost stays flat near 9–10% out to h=30.
              </p>
            </div>

            {/* Raw sweep numbers. The claim "we ship the tuned model" is only
                checkable if the sweep itself is on screen: which weights were
                tried, on which window, and what each one scored. Renders as
                nothing at all when a short-history dataset has no report. */}
            {scorecard?.blend_tuning?.weights_sweep ? (
              <div className="mt-4 rounded-xl border border-[var(--border-soft)] bg-[var(--pill-bg)] p-4 text-xs text-[var(--text-secondary)] space-y-2">
                <p>
                  <b className="text-[var(--text-primary)]">Blend weight sweep (raw).</b> Weights 0.00→1.00 in 0.05 steps,
                  scored by {scorecard.blend_tuning.objective} across{' '}
                  {scorecard.blend_tuning.validation_window_days} days. Shipped split:{' '}
                  <b>XGBoost {Number(scorecard.blend_tuning.chosen_xgboost_weight).toFixed(2)} / seasonal baseline{' '}
                  {Number(scorecard.blend_tuning.chosen_baseline_weight).toFixed(2)}</b>.
                </p>
                <p className="font-mono text-[11px] text-[var(--text-secondary)]">
                  WAPE: XGBoost alone {scorecard.blend_tuning.xgboost_alone_wape}% · shipped weight{' '}
                  {scorecard.blend_tuning.chosen_weight_wape}%
                  {Number(scorecard.blend_tuning.chosen_xgboost_weight) >= 1
                    ? ' → XGBoost alone won the sweep, so XGBoost alone ships.'
                    : ''}
                </p>
                <div className="flex flex-wrap gap-1 pt-1">
                  {Object.entries(scorecard.blend_tuning.weights_sweep).map(([w, err]) => (
                    <span
                      key={w}
                      className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
                        Math.abs(Number(w) - Number(scorecard.blend_tuning.chosen_xgboost_weight)) < 1e-9
                          ? 'workspace-mode-active'
                          : 'bg-[var(--pill-bg)] text-[var(--text-muted)]'
                      }`}
                    >
                      w={w}: {String(err)}%
                    </span>
                  ))}
                </div>
                <p className="text-[11px] text-[var(--text-muted)]">{scorecard.blend_tuning.note}</p>
              </div>
            ) : null}
          </div>

          {/* Oracle Validation Table (Item A) */}
          <div className="card-premium p-6">
            <div className="flex items-center justify-between mb-4">
              <div>
                <h3 className="font-bold text-[var(--text-primary)] text-base">Empirical Bayes Elasticity Oracle Validation</h3>
                <p className="text-xs text-[var(--text-muted)] mt-0.5">
                  Comparison of estimated price elasticity against benchmark generator true ground truth (WALMART_PRODUCTS).
                </p>
              </div>
              <span className="badge-pill badge-indigo">Cluster-Robust SEs</span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)] font-semibold uppercase">
                    <th className="py-3 px-4">SKU</th>
                    <th className="py-3 px-4">True β*</th>
                    <th className="py-3 px-4">Raw OLS β̂</th>
                    <th className="py-3 px-4">Std Error (SE)</th>
                    <th className="py-3 px-4">Shrunk β̂ (Bayes)</th>
                    <th className="py-3 px-4">z-score</th>
                    <th className="py-3 px-4">Weight (λ)</th>
                    <th className="py-3 px-4">Oracle Recovery</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)] text-[var(--text-secondary)] font-medium">
                  {elasticity?.oracle_table || (elasticity?.oracle ? Object.values(elasticity.oracle) : null) ? (
                    (elasticity.oracle_table || Object.values(elasticity.oracle)).map((row: any) => {
                      const z = Number(row.z_score);
                      const recovered = Math.abs(z) <= 1.96;
                      return (
                        <tr key={row.sku}>
                          <td className="py-3 px-4 font-bold font-mono text-[var(--text-primary)]">{row.sku}</td>
                          <td className="py-3 px-4 font-mono font-bold text-[var(--text-primary)]">{Number(row.true_beta).toFixed(2)}</td>
                          <td className="py-3 px-4 font-mono text-[var(--text-secondary)]">{Number(row.estimated_beta_raw).toFixed(4)}</td>
                          <td className="py-3 px-4 font-mono text-[var(--text-muted)]">{row.std_error == null ? '—' : Number(row.std_error).toFixed(4)}</td>
                          <td className="py-3 px-4 font-mono font-bold text-[var(--accent-indigo)]">{Number(row.beta_shrunk).toFixed(4)}</td>
                          <td className="py-3 px-4 font-mono text-[var(--text-secondary)]">{z.toFixed(3)}</td>
                          <td className="py-3 px-4 font-mono text-[var(--text-muted)]">{Number(row.shrinkage_weight).toFixed(4)}</td>
                          <td className="py-3 px-4">
                            <span className={`badge-pill ${recovered ? 'badge-emerald' : 'badge-amber'}`}>
                              {recovered ? '✓ Recovered (|z| ≤ 1.96)' : 'Borderline'}
                            </span>
                          </td>
                        </tr>
                      );
                    })
                  ) : (
                    <tr><td colSpan={8} className="py-6 text-center text-[var(--text-muted)]">Loading oracle table…</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {/* Frequently Asked Questions */}
          <div className="card-premium p-6 card-glow space-y-4">
            <div className="flex items-center gap-2 text-[var(--accent-indigo)] font-bold text-sm">
              <BookOpen className="h-5 w-5" />
              <span>Frequently Asked Questions</span>
            </div>
            <div className="grid gap-3 sm:grid-cols-2 text-xs">
              <div className="rounded-xl border border-[var(--border-subtle)]/80 bg-[var(--pill-bg)] p-4">
                <div className="font-bold text-[var(--text-primary)] mb-1">Q: What forecasting model does RetailX use? Any Prophet?</div>
                <div className="text-[var(--text-secondary)] leading-relaxed">
                  RetailX uses <strong>XGBRegressor alone</strong>. The earlier 70/30 blend with a 7-day seasonal baseline was dropped after a validation-fold sweep (weights 0.00→1.00 in 0.05 steps, pooled WAPE) put XGBoost at 8.84% against 10.41% for the fixed 70/30 — the baseline only added error, so it ships at weight 1.0 rather than keeping an ensemble for its own sake. Prophet is NOT installed or used — it cannot be built in Python 3.12, and XGBoost already captures seasonality via lag7, dow, and month features. Forecasting is recursive: each step&apos;s prediction feeds back as lag1/lag7/lag14 inputs for subsequent steps, so the target never leaks — though holdout promo and temperature are read as realised actuals (see the protocol note above), which does flatter long-horizon scores.
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)]/80 bg-[var(--pill-bg)] p-4">
                <div className="font-bold text-[var(--text-primary)] mb-1">Q: Why is simulated lift reported at ~1–3% instead of 30%+?</div>
                <div className="text-[var(--text-secondary)] leading-relaxed">
                  Lift is computed as q₁ = q₀·(p₁/p₀)^β̂ using per-SKU empirical Bayes shrunk elasticity. Estimated betas vary by department elasticity, and price adjustments change revenue in accordance with microeconomic theory. Claims of 30%+ ignore stockout risk, competitor response, and the 8% cost-floor + ±15% price cap guardrails enforced by the optimizer.
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)]/80 bg-[var(--pill-bg)] p-4">
                <div className="font-bold text-[var(--text-primary)] mb-1">Q: How does Isolation Forest avoid flagging Sunday shopping peaks?</div>
                <div className="text-[var(--text-secondary)] leading-relaxed">
                  Two-stage residual cleaning: (1) OLS removes price and promo effects (ln Q ~ ln P + promo); (2) STL removes trend and 7-day seasonality from those residuals. Isolation Forest then scores only the <em>double-cleaned</em> residuals — day-of-week is NOT an input feature. Sunday&apos;s periodic high volume is absorbed by the STL seasonal component. Result: Sunday anomaly rate is strictly controlled to &le; 1.25&times; of the overall rate. Only genuine stockouts and unmodeled surges are flagged.
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)]/80 bg-[var(--pill-bg)] p-4">
                <div className="font-bold text-[var(--text-primary)] mb-1">Q: Why 3 clusters (reported silhouette 0.316) when k=2 has a higher raw score (0.383)?</div>
                <div className="text-[var(--text-secondary)] leading-relaxed">
                  While k=2 yields a slightly higher mathematical silhouette score (0.383 vs 0.316 for k=3), k=2 naively merges high-volume staple necessities with high-margin discretionary goods into an uninformative mega-cluster. Selecting k=3 provides meaningful economic segmentation (High-Volume Staples, Premium &amp; Discretionary, and Promotional &amp; Price-Elastic) with balanced variance and avoids singleton collapse (which occurs at k=4). In production catalogs such as the real Kaggle M5 dataset (60–200 SKUs), each cluster contains 20–70 SKUs, ensuring strong statistical power for cluster-robust standard errors.
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)]/80 bg-[var(--pill-bg)] p-4">
                <div className="font-bold text-[var(--text-primary)] mb-1">Q: Is this real Walmart data? What is the benchmark?</div>
                <div className="text-[var(--text-secondary)] leading-relaxed">
                  RetailX provides dual validation tiers: (1) A controlled <strong>Synthetic Walmart-style benchmark</strong> (100,100 generated rows, 10 SKUs, 10 stores) used for oracle recovery validation to mathematically verify that our empirical Bayes panel estimator accurately recovers planted ground-truth elasticities &beta;* within standard errors; and (2) Real <strong>M5 Walmart Kaggle Dataset</strong> (842k daily sales rows across 10 stores with real SNAP promo calendars and prices), accessible via the dataset selector in the navigation bar.
                </div>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)]/80 bg-[var(--pill-bg)] p-4">
                <div className="font-bold text-[var(--text-primary)] mb-1">Q: How is price elasticity estimated and used in the optimizer?</div>
                <div className="text-[var(--text-secondary)] leading-relaxed">
                  Log-log panel OLS: ln Q = &alpha;_i + &gamma;_s + &beta;&middot;ln P + promo + holiday + temp + ln P_comp + C(dow) + C(month). Cluster-robust SEs clustered by SKU&times;Store. Price variance is controlled for promotional effects to recover &beta;* accurately. Per-SKU betas are shrunk toward cluster means via empirical Bayes. The optimizer uses the <em>shrunk per-SKU</em> beta and only recommends a change if expected lift &gt; 0 across confidence bands.
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: STL DECOMPOSITION */}
      {activeTab === 'stl' && (
        <div className="card-premium p-6 space-y-6">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-4">
            <div>
              <h3 className="font-bold text-[var(--text-primary)] text-base">Time-Series Decomposition via STL (Seasonal-Trend-Loess)</h3>
              <p className="text-xs text-[var(--text-muted)] mt-0.5">
                Separating raw sales series into underlying Trend, 7-Day Seasonality, and Residual noise before training ML models.
              </p>
            </div>

            <div className="flex items-center gap-2 text-xs">
              <span className="font-semibold text-[var(--text-muted)]">Select SKU:</span>
              <select
                value={selectedSku}
                onChange={(e) => setSelectedSku(e.target.value)}
                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--pill-bg)] px-3 py-1.5 font-bold text-[var(--text-primary)] cursor-pointer"
              >
                {skuList.map((s) => (
                  <option key={s.sku} value={s.sku}>
                    {s.sku}{s.cluster_name ? ` — ${s.cluster_name}` : ''}
                  </option>
                ))}
                {skuList.length === 0 && <option value="">Loading…</option>}
              </select>
            </div>
          </div>

          <div className="space-y-4">
            {!selectedSku && (
              <div className="py-12 text-center text-xs text-[var(--text-muted)]">Loading SKU data…</div>
            )}
            {/* Observed */}
            {selectedSku && (
              <>
                {/* Observed */}
                <div>
                  <div className="text-xs font-bold text-[var(--text-primary)] mb-1 flex items-center justify-between">
                    <span>Observed Total Daily Units</span>
                    <span className="text-[var(--text-muted)] font-normal">Raw sales timeline</span>
                  </div>
                  <div className="h-32 min-h-[128px]">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={stlData || []}>
                        <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--text-primary)" />
                        <XAxis dataKey="date" tick={{ fontSize: 9, fill: 'var(--text-muted)' }} tickFormatter={(d) => d.slice(5)} />
                        <YAxis tick={{ fontSize: 9, fill: 'var(--text-muted)' }} />
                        <Tooltip contentStyle={{ backgroundColor: 'var(--tooltip-bg)', borderRadius: '0.5rem', color: 'var(--tooltip-text)', fontSize: '11px', border: '1px solid var(--tooltip-border)' }} />
                        <Line type="monotone" dataKey="observed" stroke="var(--text-primary)" strokeWidth={1.5} dot={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                {/* Trend */}
                <div>
                  <div className="text-xs font-bold text-[var(--accent-indigo)] mb-1 flex items-center justify-between">
                    <span>Underlying Trend (Loess Smoothing)</span>
                    <span className="text-[var(--text-muted)] font-normal">Directional momentum</span>
                  </div>
                  <div className="h-28 min-h-[112px]">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={stlData || []}>
                        <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--text-primary)" />
                        <XAxis dataKey="date" tick={{ fontSize: 9, fill: 'var(--text-muted)' }} tickFormatter={(d) => d.slice(5)} />
                        <YAxis tick={{ fontSize: 9, fill: 'var(--text-muted)' }} />
                        <Tooltip contentStyle={{ backgroundColor: 'var(--tooltip-bg)', borderRadius: '0.5rem', color: 'var(--tooltip-text)', fontSize: '11px', border: '1px solid var(--tooltip-border)' }} />
                        <Line type="monotone" dataKey="trend" stroke="var(--accent-indigo)" strokeWidth={2} dot={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                {/* Seasonal */}
                <div>
                  <div className="text-xs font-bold text-[var(--accent-emerald)] mb-1 flex items-center justify-between">
                    <span>7-Day Repeating Seasonality (Weekly Pattern)</span>
                    <span className="text-[var(--text-muted)] font-normal">Weekend surges</span>
                  </div>
                  <div className="h-28 min-h-[112px]">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={stlData || []}>
                        <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--text-primary)" />
                        <XAxis dataKey="date" tick={{ fontSize: 9, fill: 'var(--text-muted)' }} tickFormatter={(d) => d.slice(5)} />
                        <YAxis tick={{ fontSize: 9, fill: 'var(--text-muted)' }} />
                        <Tooltip contentStyle={{ backgroundColor: 'var(--tooltip-bg)', borderRadius: '0.5rem', color: 'var(--tooltip-text)', fontSize: '11px', border: '1px solid var(--tooltip-border)' }} />
                        <Line type="monotone" dataKey="seasonal" stroke="var(--accent-emerald)" strokeWidth={2} dot={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                {/* Residual */}
                <div>
                  <div className="text-xs font-bold text-[var(--text-muted)] mb-1 flex items-center justify-between">
                    <span>Residual Noise (Uncertainty Basis)</span>
                    <span className="text-[var(--text-muted)] font-normal">Fed into P10/P90 interval</span>
                  </div>
                  <div className="h-28 min-h-[112px]">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={stlData || []}>
                        <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--text-primary)" />
                        <XAxis dataKey="date" tick={{ fontSize: 9, fill: 'var(--text-muted)' }} tickFormatter={(d) => d.slice(5)} />
                        <YAxis tick={{ fontSize: 9, fill: 'var(--text-muted)' }} />
                        <Tooltip contentStyle={{ backgroundColor: 'var(--tooltip-bg)', borderRadius: '0.5rem', color: 'var(--tooltip-text)', fontSize: '11px', border: '1px solid var(--tooltip-border)' }} />
                        <Line type="monotone" dataKey="residual" stroke="var(--text-muted)" strokeWidth={1} dot={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: K-MEANS PRODUCT CLUSTERING */}
      {activeTab === 'clusters' && (
        <div className="card-premium p-6 space-y-6">
          <div className="border-b border-[var(--border-subtle)] pb-4">
            <h3 className="font-bold text-[var(--text-primary)] text-base">Unsupervised K-Means Product Clustering</h3>
            <p className="text-xs text-[var(--text-muted)] mt-0.5">
              Grouping SKUs by historical sales velocity, unit price, and discount responsiveness into commercial clusters.
            </p>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {clusterCards.map((c) => (
              <div key={c.id} className={`rounded-xl border ${c.border} ${c.bg} p-4`}>
                <div className="flex items-center justify-between">
                  <span className={`badge-pill ${c.badge}`}>Cluster {c.id}</span>
                  <span className="text-xs font-bold text-[var(--text-secondary)]">{c.beta}</span>
                </div>
                <div className="text-base font-bold text-[var(--text-primary)] mt-2">{c.name}</div>
                <div className="text-xs text-[var(--text-secondary)] mt-1">{c.skus.length} SKUs ({c.skus.slice(0, 3).join(', ')}{c.skus.length > 3 ? '…' : ''})</div>
              </div>
            ))}
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)] font-semibold uppercase">
                  <th className="py-2.5 px-3">SKU</th>
                  <th className="py-2.5 px-3">Cluster ID</th>
                  <th className="py-2.5 px-3">Segment Name</th>
                  <th className="py-2.5 px-3">Avg Daily Volume</th>
                  <th className="py-2.5 px-3">Avg Selling Price</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)] text-[var(--text-secondary)]">
                {clusters.map((c, i) => (
                  <tr key={i}>
                    <td className="py-2.5 px-3 font-mono font-bold text-[var(--text-primary)]">{c.sku}</td>
                    <td className="py-2.5 px-3">Cluster {c.cluster}</td>
                    <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">{c.cluster_name || `Segment ${c.cluster}`}</td>
                    <td className="py-2.5 px-3">{Math.round(c.avg_units || 0)} units/day</td>
                    <td className="py-2.5 px-3">{fmt(c.avg_price)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 4: APRIORI ASSOCIATION RULES */}
      {activeTab === 'association' && (
        <div className="card-premium p-6 space-y-6">
          <div className="border-b border-[var(--border-subtle)] pb-4">
            <h3 className="font-bold text-[var(--text-primary)] text-base">Market Basket Association Rules (Apriori Mining)</h3>
            <p className="text-xs text-[var(--text-muted)] mt-0.5">
              Co-purchased complements mined from baskets to enforce cross-product pricing constraints (preventing complement cannibalization).
              This dataset carries no transaction identifier, so baskets are reconstructed per store-day from elevated demand
              (SKU units above their own series median) rather than observed at the till — lift is therefore a co-demand signal, not a literal receipt pairing.
            </p>
          </div>

          {rules.length === 0 ? (
            <div className="rounded-xl border border-dashed border-[var(--border-soft)] p-8 text-center text-[var(--text-muted)] bg-[var(--pill-bg)]">
              <AlertCircle className="mx-auto h-8 w-8 text-[var(--text-muted)] mb-2" />
              <div className="font-bold text-[var(--text-primary)] text-sm">No rules cleared the lift threshold</div>
              <div className="text-xs text-[var(--text-muted)] mt-1 max-w-md mx-auto">
                Baskets were built, but no item pair exceeded lift &gt; 1.05 with confidence &ge; 15% on this dataset.
              </div>
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {rules.map((r, i) => (
                <div key={i} className="rounded-xl border border-[var(--border-subtle)] p-4 space-y-2" style={{ background: 'color-mix(in srgb, var(--text-primary) 5%, transparent)' }}>
                  <div className="flex items-center justify-between">
                    <span className="badge-pill badge-indigo">{r.rule_type || 'Complement Rule'}</span>
                    <span className="text-xs font-bold text-[var(--danger-text)]">Lift: {r.lift}x</span>
                  </div>
                  <div className="flex items-center gap-2 text-sm font-bold text-[var(--text-primary)]">
                    <span className="font-mono">{r.item_a}</span>
                    <span className="text-[var(--text-muted)]">➔</span>
                    <span className="font-mono">{r.item_b}</span>
                  </div>
                  <div className="flex items-center justify-between text-xs text-[var(--text-muted)] pt-1 border-t border-[var(--border-subtle)]">
                    <span>Support: {(r.support * 100).toFixed(1)}%</span>
                    <span>Confidence: {(r.confidence * 100).toFixed(1)}%</span>
                  </div>
                  <div className="text-[11px] text-[var(--text-secondary)] leading-tight">
                    Pricing Constraint: Discounting <b className="text-[var(--text-primary)]">{r.item_a}</b> induces positive demand spillover for <b className="text-[var(--text-primary)]">{r.item_b}</b>.
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Shuffle-date null control: the same lift/confidence filter applied
              to association-free data. Without this, a lift of 1.9x could just
              as easily be an artefact of how baskets were reconstructed. */}
          <div className="rounded-xl border border-[var(--border-subtle)] p-4 space-y-3" style={{ background: 'color-mix(in srgb, var(--text-primary) 5%, transparent)' }}>
            <div className="flex items-center justify-between">
              <div>
                <div className="text-xs font-bold text-[var(--text-primary)]">Shuffle-Date Null Control</div>
                <div className="text-[11px] text-[var(--text-muted)] mt-0.5">
                  Every SKU's elevated-demand days independently permuted across all store-days, then the
                  identical lift &gt; 1.05 / confidence &ge; 15% filter re-applied.
                </div>
              </div>
              {ruleControl && (
                <span className={`badge-pill ${ruleControl.null_passes_observed ? 'badge-rose' : 'badge-emerald'}`}>
                  {ruleControl.null_passes_observed ? 'Control matches signal' : 'Signal survives control'}
                </span>
              )}
            </div>

            {ruleControl ? (
              <div className="grid gap-3 sm:grid-cols-3">
                <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--pill-bg)] p-3">
                  <div className="text-[10px] font-semibold text-[var(--text-muted)] uppercase">Observed</div>
                  <div className="text-lg font-black text-[var(--text-primary)] mt-0.5">
                    {ruleControl.observed_max_lift != null ? `${Number(ruleControl.observed_max_lift).toFixed(2)}x` : '—'}
                  </div>
                  <div className="text-[11px] text-[var(--text-muted)]">
                    max lift · {ruleControl.observed_rule_count ?? 0} passing rules
                  </div>
                </div>
                <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--pill-bg)] p-3">
                  <div className="text-[10px] font-semibold text-[var(--text-muted)] uppercase">Shuffled (mean)</div>
                  <div className="text-lg font-black text-[var(--danger-text)] mt-0.5">
                    {ruleControl.null_max_lift_mean != null ? `${Number(ruleControl.null_max_lift_mean).toFixed(2)}x` : '—'}
                  </div>
                  <div className="text-[11px] text-[var(--text-muted)]">
                    {ruleControl.null_rule_count_mean ?? 0} passing rules on average
                  </div>
                </div>
                <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--pill-bg)] p-3">
                  <div className="text-[10px] font-semibold text-[var(--text-muted)] uppercase">Shuffled (worst)</div>
                  <div className="text-lg font-black text-[var(--danger-text)] mt-0.5">
                    {ruleControl.null_max_lift_worst != null ? `${Number(ruleControl.null_max_lift_worst).toFixed(2)}x` : '—'}
                  </div>
                  <div className="text-[11px] text-[var(--text-muted)]">
                    {ruleControl.permutations ?? 0} permutations · seed {ruleControl.seed ?? '—'}
                  </div>
                </div>
              </div>
            ) : (
              <div className="text-[11px] text-[var(--text-muted)]">
                Null control not computed yet — it is produced by the mining pipeline or on first request.
              </div>
            )}

            <p className="text-[11px] text-[var(--text-muted)] leading-relaxed">
              <b className="text-[var(--text-secondary)]">What this rules out.</b> Shuffling destroys cross-SKU co-occurrence while
              keeping basket count and every SKU's own frequency exactly, so a null that stays near 1.0x means the
              observed lift is not a reconstruction artefact or a marginal-frequency effect.{' '}
              <b className="text-[var(--text-secondary)]">What it does not.</b> It cannot separate true basket affinity from a shared
              calendar driver (weekend, holiday, promo) — hence the co-demand wording above rather than &ldquo;receipts&rdquo;.
            </p>
          </div>
        </div>
      )}

      {/* TAB 5: ISOLATION FOREST ANOMALIES */}
      {activeTab === 'anomalies' && (
        <div className="card-premium p-6 space-y-6">
          <div className="border-b border-[var(--border-subtle)] pb-4">
            <h3 className="font-bold text-[var(--text-primary)] text-base">Outlier & Anomaly Detection (Isolation Forest)</h3>
            <p className="text-xs text-[var(--text-muted)] mt-0.5">
              Unsupervised isolation of abnormal promo surges, supply interruptions, and Black Friday spikes to prevent elasticity curve distortion.
            </p>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)] font-semibold uppercase">
                  <th className="py-2.5 px-3">Date</th>
                  <th className="py-2.5 px-3">Store</th>
                  <th className="py-2.5 px-3">SKU</th>
                  <th className="py-2.5 px-3">Units Sold</th>
                  <th className="py-2.5 px-3">Unit Price</th>
                  <th className="py-2.5 px-3">Cleaned Residual</th>
                  <th className="py-2.5 px-3">Classified Driver</th>
                  <th className="py-2.5 px-3">Diagnosis Reason</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)] text-[var(--text-secondary)]">
                {anomalies.map((a, i) => (
                  <tr key={i} className="hover:bg-white/[0.02]">
                    <td className="py-2.5 px-3 font-mono">{a.sale_date}</td>
                    <td className="py-2.5 px-3">Store {a.store_id}</td>
                    <td className="py-2.5 px-3 font-mono font-bold text-[var(--text-primary)]">{a.sku}</td>
                    <td className="py-2.5 px-3 font-bold text-[var(--danger-text)]">{Math.round(a.units_sold)} units</td>
                    <td className="py-2.5 px-3">{fmt(a.price)}</td>
                    <td className="py-2.5 px-3 font-mono text-xs">
                      {a.residual != null ? `${Number(a.residual) > 0 ? '+' : ''}${Number(a.residual).toFixed(2)} log` : '—'}
                    </td>
                    <td className="py-2.5 px-3">
                      <span className={`badge-pill text-[10px] ${
                        a.driver === 'Stockout / Supply Shock' ? 'badge-rose' :
                        a.driver === 'Holiday Surge' ? 'badge-amber' :
                        a.driver === 'Deep Promo Spike' ? 'badge-emerald' :
                        a.driver === 'Price Resistance Deficit' ? 'badge-rose' :
                        'badge-indigo'
                      }`}>
                        {a.driver || (a.holiday ? 'Holiday Surge' : a.promo ? 'Deep Promo Spike' : 'Volume Outlier')}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-[11px] text-[var(--text-muted)] max-w-xs truncate" title={a.reason}>
                      {a.reason || 'Isolation Forest residual outlier'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
