'use client';

import RequireAuth from '../../../components/RequireAuth';
import { api } from '../../../lib/api';
import { fmt } from '../../../lib/currency';
import { buildProductDecisionSummary, formatDemandUnits, ProductDecisionSummary } from '../../../lib/businessDecisions';
import { useParams, useSearchParams } from 'next/navigation';
import { useEffect, useState, useMemo } from 'react';
import Link from 'next/link';
import WeeklyPriceComparison from '../../../components/WeeklyPriceComparison';
import {
  Area,
  AreaChart,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  CartesianGrid,
  ReferenceLine
} from 'recharts';
import {
  ArrowLeft,
  TrendingUp,
  DollarSign,
  Sliders,
  Sparkles,
  ShieldCheck,
  Clock,
  CheckCircle2,
  AlertCircle,
  HelpCircle,
  BarChart3,
  Package,
  Layers,
  ArrowRight,
  Info
} from 'lucide-react';

export default function ProductPage() {
  return (
    <RequireAuth>
      <ProductPricingLab />
    </RequireAuth>
  );
}

function ProductPricingLab() {
  const { sku } = useParams<{ sku: string }>();
  const qs = useSearchParams();
  const store = Number(qs.get('store') || 1);

  const [product, setProduct] = useState<any>(null);
  const [horizon, setHorizon] = useState<number>(7);
  const [forecast, setForecast] = useState<any>(null);
  const [objective, setObjective] = useState<'revenue' | 'margin' | 'clearance'>('revenue');
  const [price, setPrice] = useState<number>(0);
  const [opt, setOpt] = useState<any>(null);
  const [simulation, setSimulation] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [simulating, setSimulating] = useState(false);
  const [savedId, setSavedId] = useState<number | null>(null);
  const [forecastError, setForecastError] = useState('');
  const [pricingError, setPricingError] = useState('');
  const [simulationError, setSimulationError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [loadError, setLoadError] = useState<string>('');
  const [showAnalystDetails, setShowAnalystDetails] = useState<boolean>(false);

  // Load product detail & forecast
  useEffect(() => {
    api(`/products/${sku}/${store}`).then((d: any) => {
      setProduct(d);
      setPrice(Number(d.current_price || d.list_price));
    }).catch((e: any) => {
      setLoadError(e.message || 'Product not found.');
    });
  }, [sku, store]);

  // Load demand forecast
  useEffect(() => {
    if (!sku) return;
    let active = true;
    setForecast(null);
    setForecastError('');
    api('/forecast', {
      method: 'POST',
      body: JSON.stringify({ sku, store_id: store, horizon_days: horizon }),
    })
      .then(d => { if (active) setForecast(d); })
      .catch(e => { if (active) setForecastError(e.message); });
    return () => { active = false; };
  }, [sku, store, horizon]);

  // Run optimizer when product, store, or objective changes
  useEffect(() => {
    if (!product) return;
    setLoading(true);
    setPricingError('');
    let active = true;
    const minP = Number(product.base_cost) * 1.08;
    const maxP = Number(product.current_price || product.list_price) * 1.15;
    const payload = {
      sku,
      store_id: store,
      objective,
      min_price: minP,
      max_price: maxP,
    };
    api('/optimize-price', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
      .then((d: any) => {
        if (!active) return;
        setOpt(d);
        setPrice(d.recommended_price);
      })
      .catch(e => { if (active) setPricingError(e.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [product, sku, store, objective]);

  // Live what-if price simulator debounce
  useEffect(() => {
    if (!product || !price) return;
    let active = true;
    setSimulating(true);
    setSimulation(null);
    setSimulationError('');
    setSavedId(null);
    const timer = setTimeout(async () => {
      try {
        const res = await api('/simulate-price', {
          method: 'POST',
          body: JSON.stringify({ sku, store_id: store, price, weekly: true }),
        });
        if (active) setSimulation(res);
      } catch (e: any) {
        if (active) setSimulationError(e.message);
      } finally {
        if (active) setSimulating(false);
      }
    }, 150);
    return () => { active = false; clearTimeout(timer); };
  }, [product, sku, store, price, objective]);

  const summary = useMemo(() => {
    if (!product) return null;
    return buildProductDecisionSummary(product, forecast, opt, opt?.elasticity, fmt);
  }, [product, forecast, opt]);

  async function submitRecommendation() {
    if (!simulation || simulation.price !== price || submitting || savedId) return;
    setSubmitting(true);
    try {
      const saved = await api('/recommendations', {
        method: 'POST',
        body: JSON.stringify({ sku, store_id: store, objective, scenario_price: simulation.price }),
      });
      setSavedId(saved.id);
    } catch (e: any) {
      alert(`Could not submit recommendation: ${e.message}`);
    } finally {
      setSubmitting(false);
    }
  }

  if (loadError) {
    return (
      <div className="py-24 text-center space-y-3">
        <div className="text-sm font-bold text-[var(--text-primary)]">Could not load this product</div>
        <div className="text-xs text-[var(--text-muted)]">{loadError}</div>
        <Link href="/products" className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--accent-indigo)] hover:text-[var(--accent-indigo)] transition-colors">
          <ArrowLeft className="h-3.5 w-3.5" />
          <span>Back to Product Catalog</span>
        </Link>
      </div>
    );
  }

  if (!product) {
    return (
      <div className="py-24 text-center text-sm text-[var(--text-muted)]">
        <div className="inline-block animate-spin rounded-full h-6 w-6 border-b-2 border-[var(--border-soft)] mb-2" />
        <div>Loading SKU demand series and pricing optimizer…</div>
      </div>
    );
  }

  const currentP = Number(product.current_price || product.list_price);
  const cost = Number(product.base_cost);
  const minAllowed = opt?.min_allowed || Math.round(cost * 1.08 * 100) / 100;
  const maxAllowed = opt?.max_allowed || Math.floor(currentP * 1.15 * 100) / 100;
  const sensitivityCurve = opt?.sensitivity_curve || [];

  return (
    <div className="space-y-6 animate-slide-up">
      {/* Breadcrumb & Navigation */}
      <div>
        <Link href="/products" className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--text-muted)] hover:text-[var(--accent-indigo)] mb-2 transition-colors">
          <ArrowLeft className="h-3.5 w-3.5" />
          <span>Back to Product Catalog</span>
        </Link>

        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="badge-pill badge-indigo">Cluster {product.cluster}</span>
              <span className="text-xs text-[var(--text-muted)]">Store {store} · {product.store_name}</span>
            </div>
            <h1 className="text-3xl font-extrabold tracking-tight text-[var(--text-primary)] mt-1">
              {sku} · {product.name}
            </h1>
          </div>

          <div className="flex items-center gap-2">
            <span className="badge-pill badge-slate">
              Cost: {fmt(cost)}
            </span>
            <span className="badge-pill badge-emerald font-bold">
              Current: {fmt(currentP)}
            </span>
            <span className="badge-pill badge-amber">
              Stock: {Math.round(product.inventory).toLocaleString()} units
            </span>
          </div>
        </div>
      </div>

      {savedId && (
        <div className="rounded-xl border border-[var(--border-soft)] bg-[var(--pill-bg)] p-4 text-xs font-medium text-[var(--accent-emerald)] flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 text-[var(--accent-emerald)] shrink-0" />
          <Link href={`/approvals?recommendation=${savedId}`} className="underline">View saved recommendation #{savedId}</Link>
        </div>
      )}

      {(forecastError || pricingError) && <p role="alert" className="text-sm text-[var(--danger-text)]">{forecastError || pricingError}</p>}

      {/* ── 1. PRODUCT-LEVEL BUSINESS DECISION SUMMARY CARD ── */}
      {summary && (
        <div
          className="rounded-2xl p-6 transition-all"
          style={{
            background: 'var(--card-bg)',
            border: summary.action === 'increase'
              ? '1px solid color-mix(in srgb, var(--accent-indigo) 30%, transparent)'
              : summary.action === 'decrease'
              ? '1px solid color-mix(in srgb, var(--accent-amber) 30%, transparent)'
              : '1px solid var(--border-subtle)',
            boxShadow: 'var(--card-shadow)',
          }}
        >
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b pb-4" style={{ borderColor: 'var(--border-subtle)' }}>
            <div>
              <div className="flex items-center gap-2 mb-1">
                <span className="text-sm">🏪</span>
                <span className="text-xs font-bold uppercase tracking-widest text-[var(--text-muted)]">
                  Shop Owner Business Decision Brief
                </span>
                <span className={`badge-pill text-[10px] ${
                  summary.inventoryStatus === 'low'
                    ? 'badge-rose'
                    : summary.inventoryStatus === 'excess'
                    ? 'badge-amber'
                    : 'badge-emerald'
                }`}>
                  {summary.inventoryStatusLabel}
                </span>
              </div>
              <h2 className="text-2xl font-black" style={{ color: 'var(--text-primary)' }}>
                {summary.actionText}
              </h2>
            </div>

            <a href="#price-comparison" className="btn-ghost shrink-0">Compare prices</a>
          </div>

          {/* 5 Core Decision Metrics */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mt-5">
            {/* Metric 1: Price Comparison */}
            <div className="rounded-xl p-3.5" style={{ background: 'var(--pill-bg)', border: '1px solid var(--border-subtle)' }}>
              <div className="text-[11px] font-semibold text-[var(--text-muted)] uppercase tracking-wider">
                Price Recommendation
              </div>
              <div className="mt-1 flex items-baseline gap-2">
                <span className="text-sm line-through text-[var(--text-muted)]">{fmt(summary.currentPrice)}</span>
                <ArrowRight className="h-3 w-3 text-[var(--text-muted)]" />
                <span className="text-xl font-extrabold text-[var(--text-primary)]">
                  {fmt(summary.recommendedPrice)}
                </span>
              </div>
              <div className="mt-1 text-[11px] font-semibold">
                {summary.priceDelta > 0.009 ? (
                  <span className="text-[var(--accent-emerald)]">+{summary.priceChangePct.toFixed(1)}% price revision</span>
                ) : summary.priceDelta < -0.009 ? (
                  <span className="text-[var(--accent-amber)]">{summary.priceChangePct.toFixed(1)}% promotional discount</span>
                ) : (
                  <span className="text-[var(--text-muted)]">0.0% (Hold steady)</span>
                )}
              </div>
            </div>

            {/* Metric 2: Expected Demand */}
            <div className="rounded-xl p-3.5" style={{ background: 'var(--pill-bg)', border: '1px solid var(--border-subtle)' }}>
              <div className="text-[11px] font-semibold text-[var(--text-muted)] uppercase tracking-wider">
                Forecasted Demand
              </div>
              <div className="mt-1 text-xl font-extrabold text-[var(--text-primary)]">
                {formatDemandUnits(summary.forecastedDemandDaily)} <span className="text-xs font-normal text-[var(--text-muted)]">/day</span>
              </div>
              <div className="mt-1 text-[11px] font-medium text-[var(--text-secondary)]">
                {summary.demandTrendLabel}
              </div>
            </div>

            {/* Metric 3: Expected Revenue */}
            <div className="rounded-xl p-3.5" style={{ background: 'var(--pill-bg)', border: '1px solid var(--border-subtle)' }}>
              <div className="text-[11px] font-semibold text-[var(--text-muted)] uppercase tracking-wider">
                Expected Weekly Revenue
              </div>
              <div className="mt-1 text-xl font-extrabold text-[var(--text-primary)]">
                {fmt(summary.expectedRevenueWeekly, { decimals: 0 })}
              </div>
              <div className="mt-1 text-[11px] font-semibold">
                {summary.weeklyRevenueDelta > 0 ? (
                  <span className="text-[var(--accent-emerald)]">+{fmt(summary.weeklyRevenueDelta, { decimals: 0 })} extra /wk</span>
                ) : summary.weeklyRevenueDelta < 0 ? (
                  <span className="text-[var(--accent-amber)]">{fmt(summary.weeklyRevenueDelta, { decimals: 0 })} volume tradeoff</span>
                ) : (
                  <span className="text-[var(--text-muted)]">Equilibrium baseline</span>
                )}
              </div>
            </div>

            {/* Metric 4: Expected Gross Profit */}
            <div className="rounded-xl p-3.5" style={{ background: 'var(--pill-bg)', border: '1px solid var(--border-subtle)' }}>
              <div className="text-[11px] font-semibold text-[var(--text-muted)] uppercase tracking-wider">
                Expected Weekly Profit
              </div>
              <div className="mt-1 text-xl font-extrabold text-[var(--accent-emerald)]">
                {fmt(summary.expectedMarginWeekly, { decimals: 0 })}
              </div>
              <div className="mt-1 text-[11px] font-semibold">
                {summary.weeklyMarginDelta > 0 ? (
                  <span className="text-[var(--accent-emerald)]">+{fmt(summary.weeklyMarginDelta, { decimals: 0 })} net profit /wk</span>
                ) : (
                  <span className="text-[var(--text-muted)]">Preserves baseline margin</span>
                )}
              </div>
            </div>
          </div>

          {/* Plain-Language Recommendation Rationale */}
          <div className="mt-4 rounded-xl p-4 flex flex-col md:flex-row gap-3 items-start justify-between" style={{ background: 'color-mix(in srgb, var(--text-primary) 5%, transparent)', border: '1px solid var(--border-subtle)' }}>
            <div className="space-y-1 max-w-3xl">
              <div className="flex items-center gap-1.5 text-xs font-bold text-[var(--text-primary)]">
                <Info className="h-4 w-4 text-[var(--accent-indigo)] shrink-0" />
                <span>Why RetailX recommends this:</span>
              </div>
              <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
                {summary.shopOwnerTakeaway}
              </p>
              <p className="text-[11px] text-[var(--text-muted)] pt-0.5">
                {summary.businessReason}
              </p>
            </div>

            <button
              type="button"
              onClick={() => setShowAnalystDetails(!showAnalystDetails)}
              className="text-xs font-semibold text-[var(--accent-indigo)] hover:text-[var(--accent-indigo)] underline shrink-0 self-start md:self-center"
            >
              {showAnalystDetails ? 'Hide Econometric Details ▲' : 'Show Econometric Details (β, SE, P10/P90) ▼'}
            </button>
          </div>

          {/* Collapsible Analyst Details for Quant/Examiner Inspection */}
          {showAnalystDetails && (
            <div className="mt-3 rounded-xl p-4 text-xs space-y-2 font-mono" style={{ background: 'var(--pill-bg)', border: '1px solid var(--border-soft)', color: 'var(--text-muted)' }}>
              <div className="font-bold text-[var(--text-primary)]">Econometric Identification & Guardrail Specs:</div>
              <div>• Fitted Log-Log Elasticity: β = {opt?.elasticity != null ? Number(opt.elasticity).toFixed(4) : '—'} (±{opt?.elasticity_std_error != null ? Number(opt.elasticity_std_error).toFixed(4) : '0.10'})</div>
              <div>• Active Guardrail Band: [{fmt(minAllowed)} — {fmt(maxAllowed)}] (Cost + 8% floor, ±15% price jump cap)</div>
              <div>• Active Optimization Objective: {objective.toUpperCase()}</div>
              <div>• Action Gate Filter Status: {summary.isActionGated ? 'ACTIVE (Price held at current)' : 'PASSED (Statistically identified downward slope)'}</div>
              <div>• Model Forecast Point: {formatDemandUnits(summary.forecastedDemandDaily)}/day (recursive XGBoost)</div>
            </div>
          )}
        </div>
      )}

      {/* Main Grid: Left Forecast & Attribution | Right Simulator & Sensitivity */}
      <div className="grid gap-6 lg:grid-cols-[1.3fr_1.1fr]">
        {/* Left Column: Forecast & Explainability */}
        <div className="space-y-6">
          {/* Demand Forecast Chart */}
          <div className="card-premium p-6">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b pb-4" style={{ borderColor: 'var(--border-subtle)' }}>
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="font-bold text-[var(--text-primary)] text-base">Demand Forecast &amp; Uncertainty Band</h2>
                  <span className="badge-pill badge-indigo text-[10px]">XGBoost Model</span>
                </div>
                <p className="text-xs text-[var(--text-muted)] mt-0.5">
                  Point forecast with 80% prediction interval (P10–P90) over next {horizon} days.
                </p>
              </div>

              {/* Horizon Selector */}
              <div className="flex items-center gap-1 rounded-lg border p-1 text-xs font-medium" style={{ background: 'var(--pill-bg)', borderColor: 'var(--border-subtle)' }}>
                {[7, 14, 30].map((h) => (
                  <button
                    key={h}
                    onClick={() => setHorizon(h)}
                    className={`rounded px-2.5 py-1 transition-all ${horizon === h ? 'workspace-mode-active shadow font-bold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'}`}
                  >
                    {h}D
                  </button>
                ))}
              </div>
            </div>

            {/* Recharts Area Forecast */}
            <div className="mt-6 h-72">
              {forecast ? (
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={forecast.forecast}>
                    <defs>
                      <linearGradient id="bandGradient" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="var(--accent-indigo)" stopOpacity={0.35} />
                        <stop offset="95%" stopColor="var(--accent-indigo)" stopOpacity={0.05} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="color-mix(in srgb, var(--text-primary) 6%, transparent)" />
                    <XAxis dataKey="date" tick={{ fontSize: 11, fill: 'var(--text-muted)' }} tickFormatter={(d) => d.slice(5)} />
                    <YAxis tick={{ fontSize: 11, fill: 'var(--text-muted)' }} domain={['dataMin - 1', 'dataMax + 1']} />
                    <Tooltip
                      contentStyle={{ backgroundColor: 'var(--tooltip-bg)', borderRadius: '0.75rem', color: 'var(--tooltip-text)', fontSize: '12px', border: '1px solid var(--tooltip-border)' }}
                      formatter={(val: any, name: any) => [
                        `${Number(val).toFixed(1)} units`,
                        name === 'p50' ? 'Expected (P50)' : name === 'p90' ? 'Upper Bound (P90)' : 'Lower Bound (P10)'
                      ]}
                    />
                    <Area type="monotone" dataKey="p90" stroke="var(--accent-indigo)" strokeDasharray="3 3" fillOpacity={1} fill="url(#bandGradient)" name="p90" />
                    <Area type="monotone" dataKey="p10" stroke="var(--accent-indigo)" strokeDasharray="3 3" fill="transparent" name="p10" />
                    <Line type="monotone" dataKey="p50" stroke="var(--accent-indigo)" strokeWidth={2.5} dot={{ r: 2 }} name="p50" />
                  </AreaChart>
                </ResponsiveContainer>
              ) : (
                <div className="h-full flex items-center justify-center text-xs text-[var(--text-muted)]">Loading forecast curve…</div>
              )}
            </div>

            <div className="mt-4 pt-3 border-t flex flex-wrap items-center justify-between text-xs text-[var(--text-muted)]" style={{ borderColor: 'var(--border-subtle)' }}>
              <div className="flex items-center gap-4">
                <span className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-[var(--accent-indigo)]" />
                  <span>P50 Point Forecast</span>
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-[var(--accent-indigo)]" />
                  <span>P10–P90 Conformal Interval</span>
                </span>
              </div>
              <span className="text-[11px] text-[var(--text-muted)]">Model: {forecast?.model || 'XGBoost'}</span>
            </div>
          </div>

          {/* Historical Actual Sales */}
          <div className="card-premium p-6">
            <h3 className="font-bold text-[var(--text-primary)] text-sm mb-1">Historical Actual Sales Velocity</h3>
            <p className="text-xs text-[var(--text-muted)] mb-4">Historical daily units sold from transaction records.</p>
            <div className="h-36">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={product.history || []}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="color-mix(in srgb, var(--text-primary) 6%, transparent)" />
                  <XAxis dataKey="sale_date" tick={{ fontSize: 10, fill: 'var(--text-muted)' }} tickFormatter={(d) => d.slice(5)} />
                  <YAxis tick={{ fontSize: 10, fill: 'var(--text-muted)' }} />
                  <Tooltip contentStyle={{ backgroundColor: 'var(--tooltip-bg)', borderRadius: '0.5rem', color: 'var(--tooltip-text)', fontSize: '11px', border: '1px solid var(--tooltip-border)' }} />
                  <Line type="monotone" dataKey="units_sold" stroke="var(--accent-indigo)" strokeWidth={1.5} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>

        {/* Right Column: Dynamic Price Simulator & Sensitivity Curve */}
        <div className="space-y-6">
          {/* ── 2. DYNAMIC PRICING WHAT-IF SIMULATOR ── */}
          <div id="price-comparison" className="card-premium scroll-mt-32 p-6 card-glow">
            <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: 'var(--border-subtle)' }}>
              <div>
                <h2 className="font-bold text-[var(--text-primary)] text-base flex items-center gap-1.5">
                  <Sliders className="h-4 w-4 text-[var(--accent-indigo)]" />
                  <span>Dynamic What-If Price Simulator</span>
                </h2>
                <p className="text-xs text-[var(--text-muted)] mt-0.5">Live econometric counterfactual simulation.</p>
              </div>
              <span className="badge-pill badge-emerald">Interactive</span>
            </div>

            {/* Objective Selector */}
            <div className="mt-4">
              <div className="flex items-center justify-between mb-1.5">
                <label className="text-xs font-semibold text-[var(--text-muted)] uppercase tracking-wider">
                  Target Business Objective
                </label>
                <span className="text-[11px] text-[var(--accent-indigo)] font-medium">
                  {objective === 'revenue' ? 'Maximize Total Sales Volume × Price' : objective === 'margin' ? 'Maximize Gross Profit ((P - Cost) × Demand)' : 'Fast Inventory Liquidation'}
                </span>
              </div>
              <div className="grid grid-cols-3 gap-1 rounded-xl p-1 text-xs font-semibold" style={{ background: 'var(--pill-bg)', border: '1px solid var(--border-subtle)' }}>
                <button
                  type="button"
                  onClick={() => setObjective('revenue')}
                  className={`rounded-lg py-2 transition-all ${objective === 'revenue' ? 'workspace-mode-active shadow font-bold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'}`}
                >
                  Max Revenue
                </button>
                <button
                  type="button"
                  onClick={() => setObjective('margin')}
                  className={`rounded-lg py-2 transition-all ${objective === 'margin' ? 'workspace-mode-active shadow font-bold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'}`}
                >
                  Max Margin
                </button>
                <button
                  type="button"
                  onClick={() => setObjective('clearance')}
                  className={`rounded-lg py-2 transition-all ${objective === 'clearance' ? 'workspace-mode-active shadow font-bold' : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'}`}
                >
                  Clearance
                </button>
              </div>
            </div>

            {/* Price Slider */}
            <div className="mt-5 p-4 rounded-xl" style={{ background: 'var(--pill-bg)', border: '1px solid var(--border-subtle)' }}>
              <div className="flex items-center justify-between text-xs mb-2">
                <span className="font-semibold text-[var(--text-secondary)]">Simulate Test Shelf Price</span>
                <div className="flex items-baseline gap-2">
                  <span className="text-2xl font-black text-[var(--accent-indigo)]">{fmt(price)}</span>
                  <span className="text-xs font-bold" style={{ color: price > currentP ? 'var(--accent-emerald)' : price < currentP ? 'var(--accent-amber)' : 'var(--text-muted)' }}>
                    ({price > currentP ? `+${fmt(price - currentP)}` : price < currentP ? `-${fmt(currentP - price)}` : 'Current'})
                  </span>
                </div>
              </div>
              <input
                type="range"
                aria-label="Simulated test price"
                min={minAllowed}
                max={maxAllowed}
                step="0.01"
                value={price}
                onChange={(e) => setPrice(Number(e.target.value))}
                className="w-full h-2 rounded-lg appearance-none cursor-pointer accent-[var(--icon-accent)] bg-[var(--text-secondary)]"
              />
              <div className="flex justify-between text-[11px] text-[var(--text-muted)] mt-1.5 font-mono">
                <span>Floor: {fmt(minAllowed)}</span>
                <span>Current: {fmt(currentP)}</span>
                <span>Cap: {fmt(maxAllowed)}</span>
              </div>
            </div>

            {/* Optimal Price Callout for Active Objective */}
            {opt && (
              <div className="mt-4 rounded-xl p-3 text-xs flex items-center justify-between" style={{ background: 'color-mix(in srgb, var(--accent-indigo) 8%, transparent)', border: '1px solid color-mix(in srgb, var(--accent-indigo) 20%, transparent)' }}>
                <div>
                  <span className="text-[var(--text-muted)]">Optimal price for <strong>{objective.toUpperCase()}</strong>: </span>
                  <strong className="text-[var(--accent-indigo)] font-mono text-sm">{fmt(opt.recommended_price)}</strong>
                </div>
                <button
                  type="button"
                  onClick={() => setPrice(opt.recommended_price)}
                  className="text-[11px] font-bold text-[var(--accent-indigo)] hover:text-[var(--accent-indigo)] underline"
                >
                  Snap to Optimal
                </button>
              </div>
            )}

            {simulationError && <p role="alert" className="mt-4 text-xs text-[var(--danger-text)]">{simulationError}</p>}
            {simulating && <p role="status" className="mt-4 text-xs">Calculating the 7-day comparison…</p>}
            {simulation && (
              <div className="mt-4 space-y-3">
                <WeeklyPriceComparison scenario={simulation} />
                <p className="text-xs text-[var(--text-muted)]">Projected totals based on the seven daily demand forecasts.</p>

                {/* Submit Action */}
                <button
                  disabled={loading || submitting || simulating || simulation.price !== price || Boolean(savedId)}
                  onClick={submitRecommendation}
                  className="btn-brand mt-2 w-full"
                >
                  {submitting ? 'Submitting…' : savedId ? 'Recommendation saved' : `Submit Recommendation (${fmt(price)}) for Approval`}
                </button>
              </div>
            )}
          </div>

          {/* Interactive Sensitivity Curve */}
          <div className="card-premium p-6">
            <div className="border-b pb-3 mb-4" style={{ borderColor: 'var(--border-subtle)' }}>
              <h3 className="font-bold text-[var(--text-primary)] text-sm flex items-center gap-1.5">
                <BarChart3 className="h-4 w-4 text-[var(--accent-indigo)]" />
                <span>Price Sensitivity &amp; Revenue Curve</span>
              </h3>
              <p className="text-xs text-[var(--text-muted)] mt-0.5">
                Concave revenue curve showing peak returns across allowed prices.
              </p>
            </div>

            <div className="h-52">
              {sensitivityCurve.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={sensitivityCurve}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="color-mix(in srgb, var(--text-primary) 6%, transparent)" />
                    <XAxis dataKey="price" tick={{ fontSize: 10, fill: 'var(--text-muted)' }} tickFormatter={(p) => fmt(p, { decimals: 0 })} />
                    <YAxis tick={{ fontSize: 10, fill: 'var(--text-muted)' }} />
                    <Tooltip contentStyle={{ backgroundColor: 'var(--tooltip-bg)', borderRadius: '0.5rem', color: 'var(--tooltip-text)', fontSize: '11px', border: '1px solid var(--tooltip-border)' }} />
                    <Line type="monotone" dataKey="revenue" stroke="var(--accent-indigo)" strokeWidth={2} dot={false} name="Revenue" />
                    <Line type="monotone" dataKey="margin" stroke="var(--accent-violet)" strokeDasharray="5 3" strokeWidth={2} dot={false} name="Profit" />
                    {price && <ReferenceLine x={price} stroke="var(--accent-amber)" strokeDasharray="3 3" label={{ value: 'Test Price', fill: 'var(--accent-amber)', fontSize: 10 }} />}
                  </LineChart>
                </ResponsiveContainer>
              ) : (
                <div className="h-full flex items-center justify-center text-xs text-[var(--text-muted)]">Loading sensitivity curve…</div>
              )}
            </div>

            <div className="mt-3 flex items-center justify-between text-xs text-[var(--text-muted)]">
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-[var(--accent-indigo)]" />
                <span>Projected Revenue</span>
              </span>
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-[var(--accent-violet)]" />
                <span>Expected Profit</span>
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
