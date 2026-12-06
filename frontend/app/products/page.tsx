'use client';

import RequireAuth from '../../components/RequireAuth';
import Sparkline from '../../components/Sparkline';
import { api, apiPaged } from '../../lib/api';
import { fmt } from '../../lib/currency';
import { computeInventoryCoverage, computeDemandTrend, formatDemandUnits } from '../../lib/businessDecisions';
import Link from 'next/link';
import { useEffect, useState, useMemo } from 'react';
import { useSearchParams } from 'next/navigation';
import {
  Search,
  Store,
  ArrowUpRight,
  ChevronRight,
  Tag,
  Package2,
  SlidersHorizontal,
  TrendingUp,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Info,
  DollarSign
} from 'lucide-react';

export default function Products() {
  return (
    <RequireAuth>
      <Catalog />
    </RequireAuth>
  );
}

const CLUSTER_COLORS: Record<string, { badge: string; accent: string }> = {
  '0': { badge: 'badge-slate',   accent: 'var(--text-muted)' },
  '1': { badge: 'badge-emerald', accent: 'var(--accent-emerald)' },
  '2': { badge: 'badge-indigo',  accent: 'var(--danger-text)' },
  '3': { badge: 'badge-amber',   accent: 'var(--accent-amber)' },
  '4': { badge: 'badge-violet',  accent: 'var(--accent-violet)' },
};

function bufferLabel(inventory: number, sparkline: number[]) {
  const avg = sparkline && sparkline.length > 0
    ? sparkline.reduce((a: number, b: number) => a + b, 0) / sparkline.length
    : 0;
  const cov = computeInventoryCoverage(inventory, avg);

  if (cov.status === 'out_of_stock') {
    return (
      <span
        className="text-[10px] font-bold rounded-full px-2 py-0.5"
        style={{ background: 'color-mix(in srgb, var(--danger-text) 15%, transparent)', color: 'var(--danger-text)', border: '1px solid color-mix(in srgb, var(--danger-text) 30%, transparent)' }}
      >
        Out of Stock
      </span>
    );
  }
  if (cov.status === 'dormant') {
    return (
      <span
        className="text-[10px] font-medium rounded-full px-2 py-0.5"
        style={{ background: 'color-mix(in srgb, var(--text-muted) 12%, transparent)', color: 'var(--text-secondary)', border: '1px solid color-mix(in srgb, var(--text-muted) 20%, transparent)' }}
        title="Zero units sold in past 14 days"
      >
        Dormant (0 sales)
      </span>
    );
  }
  if (cov.status === 'low') {
    return (
      <span
        className="text-[10px] font-bold rounded-full px-2 py-0.5"
        style={{ background: 'color-mix(in srgb, var(--danger-text) 12%, transparent)', color: 'var(--danger-text)', border: '1px solid color-mix(in srgb, var(--danger-text) 20%, transparent)' }}
      >
        Low · {cov.days}d
      </span>
    );
  }
  if (cov.status === 'excess') {
    return (
      <span
        className="text-[10px] font-medium rounded-full px-2 py-0.5"
        style={{ background: 'color-mix(in srgb, var(--accent-amber) 12%, transparent)', color: 'var(--accent-amber)', border: '1px solid color-mix(in srgb, var(--accent-amber) 20%, transparent)' }}
      >
        Excess · {cov.days ? `${cov.days}d` : '>90d'}
      </span>
    );
  }
  return (
    <span
      className="text-[10px] font-medium rounded-full px-2 py-0.5"
      style={{ background: 'color-mix(in srgb, var(--accent-indigo) 10%, transparent)', color: 'var(--accent-emerald)', border: '1px solid color-mix(in srgb, var(--accent-indigo) 20%, transparent)' }}
    >
      Healthy · {cov.days}d
    </span>
  );
}

function Catalog() {
  const searchParams = useSearchParams();
  const initialCluster = searchParams.get('cluster');

  const [items, setItems] = useState<any[]>([]);
  const [recsMap, setRecsMap] = useState<Map<string, any>>(new Map());
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [selectedCluster, setSelectedCluster] = useState<string>(initialCluster || 'all');
  const [selectedStore, setSelectedStore] = useState<string>('all');
  const [quickFilter, setQuickFilter] = useState<'all' | 'low_stock' | 'excess_stock' | 'raise_price' | 'cut_price'>('all');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [clusterData, setClusterData] = useState<any[]>([]);
  const [elasticityMap, setElasticityMap] = useState<Record<string, any>>({});
  const [storeList, setStoreList] = useState<any[]>([]);
  const [viewMode, setViewMode] = useState<'shop_owner' | 'analyst'>('shop_owner');
  const [page, setPage] = useState(0);
  const [total, setTotal] = useState(0);
  const PAGE_SIZE = 60;

  useEffect(() => {
    const saved = localStorage.getItem('retailx_view_mode') as 'shop_owner' | 'analyst';
    if (saved) setViewMode(saved);

    const onModeChange = (e: any) => {
      if (e.detail) setViewMode(e.detail);
    };
    window.addEventListener('retailx-view-mode-change', onModeChange);
    return () => window.removeEventListener('retailx-view-mode-change', onModeChange);
  }, []);

  useEffect(() => {
    const handle = setTimeout(() => {
      setDebouncedSearch(search);
      setPage(0);
    }, 300);
    return () => clearTimeout(handle);
  }, [search]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');

    let query = `/products?search=${encodeURIComponent(debouncedSearch)}`
      + `&limit=${PAGE_SIZE}&offset=${page * PAGE_SIZE}`;
    if (selectedCluster !== 'all') query += `&cluster=${selectedCluster}`;
    if (selectedStore !== 'all') query += `&store_id=${selectedStore}`;

    apiPaged(query)
      .then(({ items: rows, total: count }) => {
        if (cancelled) return;
        if (rows.length === 0 && count > 0 && page > 0) {
          setPage(Math.max(0, Math.ceil(count / PAGE_SIZE) - 1));
          return;
        }
        setItems(rows);
        setTotal(count);
      })
      .catch(() => { if (!cancelled) setError('Could not load the product catalog.'); })
      .finally(() => { if (!cancelled) setLoading(false); });

    return () => { cancelled = true; };
  }, [debouncedSearch, selectedCluster, selectedStore, page]);

  useEffect(() => {
    Promise.all([
      api('/mining/clusters').catch(() => []),
      api('/elasticity').catch(() => ({})),
      api('/stores').catch(() => []),
      api('/recommendations?status=all').catch(() => []),
    ]).then(([cl, el, st, recs]) => {
      if (Array.isArray(cl)) setClusterData(cl);
      if (el?.clusters) setElasticityMap(el.clusters);
      if (Array.isArray(st)) setStoreList(st);
      if (Array.isArray(recs)) {
        const m = new Map<string, any>();
        for (const r of recs) {
          m.set(`${r.sku}_${r.store_id}`, r);
          if (!m.has(r.sku)) m.set(r.sku, r);
        }
        setRecsMap(m);
      }
    });
  }, []);

  const distinctClusters = useMemo(() => {
    const map = new Map<number, string>();
    for (const c of clusterData) {
      if (c.cluster && !map.has(c.cluster)) {
        map.set(c.cluster, c.cluster_name || `Cluster ${c.cluster}`);
      }
    }
    if (map.size === 0) {
      for (const it of items) {
        if (it.cluster && !map.has(it.cluster)) {
          map.set(it.cluster, `Cluster ${it.cluster}`);
        }
      }
    }
    return Array.from(map.entries())
      .map(([id, name]) => ({ id, name }))
      .sort((a, b) => a.id - b.id);
  }, [clusterData, items]);

  // Client-side quick filter
  const filteredItems = useMemo(() => {
    if (quickFilter === 'all') return items;
    return items.filter((x) => {
      const avg = x.sparkline && x.sparkline.length > 0
        ? x.sparkline.reduce((a: number, b: number) => a + b, 0) / x.sparkline.length
        : 0;
      const cov = computeInventoryCoverage(x.inventory, avg);
      const rec = recsMap.get(`${x.sku}_${x.store_id}`) || recsMap.get(x.sku);
      const p0 = Number(x.current_price);
      const p1 = Number(rec?.override_price || rec?.recommended_price || p0);
      const diff = p1 - p0;

      if (quickFilter === 'low_stock') return cov.status === 'low' || cov.status === 'out_of_stock';
      if (quickFilter === 'excess_stock') return cov.status === 'excess' || cov.status === 'dormant';
      if (quickFilter === 'raise_price') return diff > 0.01;
      if (quickFilter === 'cut_price') return diff < -0.01;
      return true;
    });
  }, [items, quickFilter, recsMap]);

  return (
    <div className="space-y-6 animate-slide-up">
      {/* Header */}
      <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between pb-6"
        style={{ borderBottom: '1px solid color-mix(in srgb, var(--text-primary) 6%, transparent)' }}>
        <div>
          <div className="flex items-center gap-2 mb-1.5">
            <Package2 className="h-3.5 w-3.5" style={{ color: 'var(--accent-indigo)' }} />
            <span className="text-xs font-bold uppercase tracking-widest" style={{ color: 'var(--accent-indigo)' }}>
              RetailX Product Catalog
            </span>
          </div>
          <h1 className="section-title" style={{ color: 'var(--text-primary)' }}>
            Product Decisions &amp; Price Catalog
          </h1>
          <p className="mt-1 text-sm max-w-2xl" style={{ color: 'var(--text-secondary)' }}>
            {viewMode === 'shop_owner'
              ? 'Store Owner view: Clear business actions, demand expectations, weekly earnings, and inventory buffers.'
              : 'Analyst view: Live prices, unit velocities, econometric elasticity segments, and guardrail bands.'}
          </p>
        </div>

        {/* Search */}
        <div className="relative w-full md:w-72">
          <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 pointer-events-none" style={{ color: 'var(--text-muted)' }} />
          <input
            className="input-dark pl-10"
            aria-label="Search products"
            placeholder="Search SKU, item name, category…"
            value={search}
            onChange={e => setSearch(e.target.value)}
          />
        </div>
      </div>

      {/* Quick Filters for Shop Owner Action Directives */}
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-bold uppercase tracking-wider text-[var(--text-muted)] mr-1">
          Quick Filter:
        </span>
        <button
          onClick={() => setQuickFilter('all')}
          className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition-all ${
            quickFilter === 'all'
              ? 'workspace-mode-active shadow font-bold'
              : 'border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
          }`}
        >
          All Products ({items.length})
        </button>
        <button
          onClick={() => setQuickFilter('raise_price')}
          className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-all ${
            quickFilter === 'raise_price'
              ? 'workspace-mode-active shadow font-bold'
              : 'border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--accent-emerald)]'
          }`}
        >
          <span>💰 Raise Price Opportunity</span>
        </button>
        <button
          onClick={() => setQuickFilter('cut_price')}
          className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-all ${
            quickFilter === 'cut_price'
              ? 'workspace-mode-active shadow font-bold'
              : 'border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--accent-amber)]'
          }`}
        >
          <span>⚡ Promo / Markdown</span>
        </button>
        <button
          onClick={() => setQuickFilter('low_stock')}
          className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-all ${
            quickFilter === 'low_stock'
              ? 'workspace-mode-active shadow font-bold'
              : 'border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--danger-text)]'
          }`}
        >
          <span>🚨 Low Stock (&lt;7d)</span>
        </button>
        <button
          onClick={() => setQuickFilter('excess_stock')}
          className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-all ${
            quickFilter === 'excess_stock'
              ? 'workspace-mode-active shadow font-bold'
              : 'border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-secondary)]'
          }`}
        >
          <span>⚠️ Excess / Dormant Stock</span>
        </button>
      </div>

      {/* Cluster and Store Selectors */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Cluster tabs */}
        <div
          className="flex flex-wrap items-center gap-1 rounded-xl p-1"
          style={{ background: 'color-mix(in srgb, var(--text-primary) 5%, transparent)', border: '1px solid color-mix(in srgb, var(--text-primary) 7%, transparent)' }}
        >
          <button
            onClick={() => { setSelectedCluster('all'); setPage(0); }}
            className="rounded-lg px-3 py-1.5 text-xs font-medium transition-all"
            style={{
              background: selectedCluster === 'all' ? 'color-mix(in srgb, var(--accent-indigo) 20%, transparent)' : 'transparent',
              color: selectedCluster === 'all' ? 'var(--accent-indigo)' : 'var(--text-secondary)',
              border: selectedCluster === 'all' ? '1px solid color-mix(in srgb, var(--accent-indigo) 30%, transparent)' : '1px solid transparent',
            }}
          >
            All Clusters
          </button>
          {distinctClusters.map(c => {
            const isActive = selectedCluster === String(c.id);
            const meta = CLUSTER_COLORS[String(c.id)] || CLUSTER_COLORS['1'];
            return (
              <button
                key={c.id}
                onClick={() => { setSelectedCluster(String(c.id)); setPage(0); }}
                className="rounded-lg px-3 py-1.5 text-xs font-medium transition-all"
                style={{
                  background: isActive ? `${meta.accent}22` : 'transparent',
                  color: isActive ? meta.accent : 'var(--text-secondary)',
                  border: isActive ? `1px solid ${meta.accent}44` : '1px solid transparent',
                }}
              >
                {c.name}
              </button>
            );
          })}
        </div>

        {/* Store selector */}
        <div
          className="flex items-center gap-2 rounded-xl px-3 py-1.5 text-xs"
          style={{
            background: 'color-mix(in srgb, var(--text-primary) 5%, transparent)',
            border: '1px solid color-mix(in srgb, var(--text-primary) 7%, transparent)',
            color: 'var(--text-secondary)',
          }}
        >
          <Store className="h-3.5 w-3.5 opacity-50" />
          <select
            aria-label="Filter by store"
            value={selectedStore}
            onChange={e => { setSelectedStore(e.target.value); setPage(0); }}
            className="bg-transparent font-medium focus:outline-none cursor-pointer"
            style={{ color: 'var(--text-primary)' }}
          >
            <option value="all">All Stores</option>
            {storeList.map(s => (
              <option key={s.store_id} value={String(s.store_id)}>
                Store {s.store_id} · {s.name}
              </option>
            ))}
          </select>
          <SlidersHorizontal className="h-3.5 w-3.5 opacity-30" />
        </div>
      </div>

      {error && (
        <div
          className="rounded-xl px-5 py-4 text-sm"
          style={{ background: 'color-mix(in srgb, var(--danger-text) 8%, transparent)', border: '1px solid color-mix(in srgb, var(--danger-text) 15%, transparent)', color: 'var(--danger-text)' }}
        >
          {error}
        </div>
      )}

      {/* Product List */}
      {loading ? (
        <div className="space-y-3">
          {[...Array(6)].map((_, i) => (
            <div key={i} className="card-premium h-[88px] shimmer" style={{ animationDelay: `${i * 0.07}s` }} />
          ))}
        </div>
      ) : filteredItems.length === 0 ? (
        <div
          className="card-premium py-20 text-center text-sm"
          style={{ color: 'var(--text-muted)' }}
        >
          No products found matching the selected filter criteria.
        </div>
      ) : (
        <div className="grid gap-3">
          {filteredItems.map((x) => {
            const cMeta = clusterData.find(cd => cd.sku === x.sku) || {};
            const clusterName = cMeta.cluster_name || (x.cluster ? `Cluster ${x.cluster}` : 'General');
            const skuBeta = x.elasticity ?? elasticityMap[String(x.cluster)]?.beta;
            const skuSe = x.elasticity_std_error;
            const betaDisplay = skuBeta != null
              ? `β = ${Number(skuBeta).toFixed(2)}${skuSe != null ? ` (±${Number(skuSe).toFixed(2)})` : ''}`
              : '';
            const clusterColors = CLUSTER_COLORS[String(x.cluster || 1)] || CLUSTER_COLORS['1'];
            const marginPct = (((x.current_price - x.base_cost) / x.current_price) * 100).toFixed(0);

            // Reconciled recommendations & demand estimates
            const rec = recsMap.get(`${x.sku}_${x.store_id}`) || recsMap.get(x.sku);
            const currP = Number(x.current_price);
            const recP = Number(rec?.override_price || rec?.recommended_price || currP);
            const priceDiff = recP - currP;
            const isRaise = priceDiff > 0.01;
            const isCut = priceDiff < -0.01;

            const avgSales = x.sparkline && x.sparkline.length > 0
              ? x.sparkline.reduce((a: number, b: number) => a + b, 0) / x.sparkline.length
              : 1;

            const expectedDemand = Number(rec?.expected_demand != null ? rec.expected_demand : avgSales);
            const weeklyRevenue = Number(rec?.expected_revenue ? rec.expected_revenue * 7 : (currP * expectedDemand * 7));
            const weeklyMargin = Number(rec?.expected_margin ? rec.expected_margin * 7 : ((currP - x.base_cost) * expectedDemand * 7));
            const trend = computeDemandTrend(x.sparkline, []);

            // Business Recommendation Reason
            let reasonText = 'Maintain current shelf price to protect sales baseline.';
            if (rec?.reason && rec.reason.includes('hold price')) {
              reasonText = 'Demand elasticity is statistically inconclusive: hold price to prevent risking customer volume.';
            } else if (isRaise) {
              reasonText = 'Inelastic staple: customers purchase consistently. Raising price captures higher margin with minimal volume impact.';
            } else if (isCut) {
              reasonText = 'Price-sensitive item: promotional discount stimulates higher volume and grows weekly revenue.';
            }

            return (
              <Link
                key={x.sku + x.store_id}
                href={`/products/${x.sku}?store=${x.store_id}`}
                className="card-premium flex min-w-0 flex-col gap-4 p-5 md:flex-row md:items-center md:justify-between group transition-all"
                onMouseEnter={e => {
                  (e.currentTarget as HTMLElement).style.borderColor = `${clusterColors.accent}44`;
                }}
                onMouseLeave={e => {
                  (e.currentTarget as HTMLElement).style.borderColor = '';
                }}
              >
                {/* Left product info & business recommendation */}
                <div className="flex-1 min-w-0 space-y-2">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-extrabold text-sm transition-colors group-hover:text-gradient truncate" style={{ color: 'var(--text-primary)' }}>
                      {x.sku} · {x.name}
                    </span>
                    <span className={`badge-pill shrink-0 whitespace-nowrap ${clusterColors.badge}`}>
                      {clusterName}
                    </span>
                    {/* Action directive pill */}
                    {isRaise ? (
                      <span className="badge-pill badge-emerald text-[10px] font-bold">
                        ▲ Raise Price to {fmt(recP)} (+{(((recP - currP)/currP)*100).toFixed(1)}%)
                      </span>
                    ) : isCut ? (
                      <span className="badge-pill badge-amber text-[10px] font-bold">
                        ▼ Promo Discount to {fmt(recP)} ({(((recP - currP)/currP)*100).toFixed(1)}%)
                      </span>
                    ) : (
                      <span className="badge-pill badge-slate text-[10px]">
                        ✓ Maintain at {fmt(currP)}
                      </span>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-3 text-xs" style={{ color: 'var(--text-muted)' }}>
                    <span className="flex items-center gap-1">
                      <Tag className="h-3 w-3 opacity-60" />
                      <span>{x.category}</span>
                    </span>
                    <span className="opacity-30">·</span>
                    <span className="flex items-center gap-1">
                      <Store className="h-3 w-3 opacity-60" />
                      <span>{x.store_name} (Store {x.store_id})</span>
                    </span>
                    <span className="opacity-30">·</span>
                    <span className="font-semibold text-[var(--accent-indigo)]">
                      Demand: {trend.label}
                    </span>
                    {viewMode === 'analyst' && betaDisplay && (
                      <>
                        <span className="opacity-30">·</span>
                        <span style={{ color: 'var(--text-secondary)' }}>{betaDisplay}</span>
                      </>
                    )}
                  </div>

                  {/* Recommendation Reason */}
                  <div className="text-[11px] leading-relaxed text-[var(--text-secondary)] flex items-center gap-1.5">
                    <Info className="h-3.5 w-3.5 text-[var(--accent-indigo)] shrink-0" />
                    <span><strong>Recommendation:</strong> {reasonText}</span>
                  </div>
                </div>

                {/* Right metrics: Price, Demand & Inventory */}
                <div className="flex items-center justify-between gap-6 md:justify-end shrink-0 border-t md:border-t-0 pt-3 md:pt-0">
                  {/* Forecasted Demand */}
                  <div className="w-[120px] shrink-0 text-right">
                    <div className="text-[10px] mb-0.5 uppercase tracking-wider text-[var(--text-muted)]">Expected Demand</div>
                    <div className="font-bold text-xs text-[var(--text-primary)]">
                      {formatDemandUnits(expectedDemand)}/d
                    </div>
                    <div className="text-[10px] text-[var(--text-muted)]">
                      ~{formatDemandUnits(expectedDemand * 7)}/wk
                    </div>
                  </div>

                  {/* Expected Financials */}
                  <div className="w-[130px] shrink-0 text-right">
                    <div className="text-[10px] mb-0.5 uppercase tracking-wider text-[var(--text-muted)]">Expected Earnings</div>
                    <div className="font-extrabold text-sm text-[var(--text-primary)]">
                      {fmt(weeklyRevenue, { decimals: 0 })} <span className="text-[10px] font-normal text-[var(--text-muted)]">rev</span>
                    </div>
                    <div className="text-[11px] text-[var(--accent-emerald)] font-bold">
                      {fmt(weeklyMargin, { decimals: 0 })} profit/wk
                    </div>
                  </div>

                  {/* Price & Cost */}
                  <div className="w-[120px] shrink-0 text-right">
                    <div className="text-[10px] mb-0.5 uppercase tracking-wider text-[var(--text-muted)]">Price / Cost</div>
                    <div className="font-extrabold text-sm whitespace-nowrap" style={{ color: 'var(--text-primary)' }}>
                      {fmt(x.current_price)}
                    </div>
                    <div className="text-[10px] whitespace-nowrap text-[var(--text-muted)]">
                      Cost {fmt(x.base_cost)} · <span className="text-[var(--accent-emerald)] font-semibold">{marginPct}% mg</span>
                    </div>
                  </div>

                  {/* Inventory & Buffer */}
                  <div className="w-[110px] shrink-0 text-right hidden sm:block">
                    <div className="text-xs font-semibold whitespace-nowrap text-[var(--text-secondary)]">
                      {Math.round(x.inventory).toLocaleString()} units
                    </div>
                    <div className="mt-0.5">
                      {bufferLabel(x.inventory, x.sparkline)}
                    </div>
                  </div>

                  {/* Arrow */}
                  <div
                    className="flex h-8 w-8 items-center justify-center rounded-lg transition-all group-hover:bg-[var(--pill-bg)] group-hover:text-[var(--nav-active-text)]"
                    style={{ background: 'color-mix(in srgb, var(--text-primary) 5%, transparent)', color: 'var(--text-muted)' }}
                  >
                    <ChevronRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
                  </div>
                </div>
              </Link>
            );
          })}
        </div>
      )}

      {/* Pager */}
      {!loading && !error && total > PAGE_SIZE && (
        <div className="flex flex-col gap-3 pt-2 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
            Showing {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, total)} of {total} products
          </p>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setPage(p => Math.max(0, p - 1))}
              disabled={page === 0}
              aria-label="Previous page of products"
              className="rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-40"
              style={{ border: '1px solid color-mix(in srgb, var(--text-primary) 10%, transparent)', color: 'var(--text-secondary)' }}
            >
              Previous
            </button>
            <span className="text-xs tabular-nums" style={{ color: 'var(--text-muted)' }}>
              Page {page + 1} of {Math.max(1, Math.ceil(total / PAGE_SIZE))}
            </span>
            <button
              type="button"
              onClick={() => setPage(p => p + 1)}
              disabled={(page + 1) * PAGE_SIZE >= total}
              aria-label="Next page of products"
              className="rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-40"
              style={{ border: '1px solid color-mix(in srgb, var(--text-primary) 10%, transparent)', color: 'var(--text-secondary)' }}
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
