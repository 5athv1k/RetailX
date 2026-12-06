'use client';

import RequireAuth from '../../components/RequireAuth';
import { api } from '../../lib/api';
import { fmt } from '../../lib/currency';
import { formatDemandUnits } from '../../lib/businessDecisions';
import WeeklyPriceComparison from '../../components/WeeklyPriceComparison';
import { useEffect, useState } from 'react';
import {
  ShieldCheck,
  Check,
  X,
  Edit3,
  ArrowUpRight,
  Clock,
  CheckCircle2,
  XCircle,
  RotateCcw,
  ChevronRight,
} from 'lucide-react';

export default function Approvals() {
  return (
    <RequireAuth>
      <ApprovalQueue />
    </RequireAuth>
  );
}

const STATUS_TABS = ['pending', 'approved', 'rejected', 'overridden', 'history', 'all'];

const STATUS_META: Record<string, { badge: string; label: string; icon: any }> = {
  pending:    { badge: 'badge-amber',   label: 'PENDING',    icon: Clock },
  approved:   { badge: 'badge-emerald', label: 'APPROVED',   icon: CheckCircle2 },
  rejected:   { badge: 'badge-rose',    label: 'REJECTED',   icon: XCircle },
  overridden: { badge: 'badge-indigo',  label: 'OVERRIDDEN', icon: RotateCcw },
};

function ApprovalQueue() {
  const [items, setItems] = useState<any[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>('pending');
  const [user, setUser] = useState<any>(null);
  const [overrides, setOverrides] = useState<Record<number, string>>({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [viewMode, setViewMode] = useState<'shop_owner' | 'analyst'>('shop_owner');
  const [expandedDetails, setExpandedDetails] = useState<Record<number, boolean>>({});

  useEffect(() => {
    const saved = localStorage.getItem('retailx_view_mode') as 'shop_owner' | 'analyst';
    if (saved) setViewMode(saved);

    const onModeChange = (e: any) => {
      setViewMode(e.detail || (localStorage.getItem('retailx_view_mode') as any) || 'shop_owner');
    };
    window.addEventListener('retailx-view-mode-change', onModeChange);
    return () => window.removeEventListener('retailx-view-mode-change', onModeChange);
  }, []);

  async function load(status = statusFilter) {
    setLoading(true);
    try {
      setError('');
      const recommendation = new URLSearchParams(window.location.search).get('recommendation');
      const query = recommendation ? `rec_id=${encodeURIComponent(recommendation)}` : `status=${status}`;
      const data = await api(`/recommendations?${query}`);
      setItems(data);
    } catch {
      setError('Could not load recommendations queue.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    try { setUser(JSON.parse(localStorage.getItem('retailiq_user') || '{}')); } catch { setUser(null); }
    load(statusFilter);
  }, [statusFilter]);

  async function decide(id: number, decision: 'approved' | 'rejected' | 'overridden') {
    setBusy(id);
    try {
      const override = Number(overrides[id]);
      await api(`/recommendations/${id}/decision`, {
        method: 'POST',
        body: JSON.stringify({
          decision,
          ...(decision === 'overridden' ? { override_price: override } : {}),
        }),
      });
      await load();
    } catch (e: any) {
      setError(e.message || 'The decision could not be saved.');
    } finally {
      setBusy(null);
    }
  }

  const isManager = user?.role === 'manager';

  function handleViewModeChange(mode: 'shop_owner' | 'analyst') {
    localStorage.setItem('retailx_view_mode', mode);
    setViewMode(mode);
    window.dispatchEvent(new CustomEvent('retailx-view-mode-change', { detail: mode }));
  }


  return (
    <div className="space-y-6 animate-slide-up">
      {/* Header */}
      <div className="pb-6" style={{ borderBottom: '1px solid var(--border-subtle)' }}>
        <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 mb-2">
              <ShieldCheck className="h-3.5 w-3.5" style={{ color: 'var(--accent-indigo)' }} />
              <span className="text-xs font-bold uppercase tracking-widest" style={{ color: 'var(--accent-indigo)' }}>
                Human-In-The-Loop Governance
              </span>
            </div>
            <h1 className="section-title" style={{ color: 'var(--text-primary)' }}>
              Price Approval &amp; Audit Queue
            </h1>
            <p className="mt-1 text-sm max-w-2xl" style={{ color: 'var(--text-secondary)' }}>
              {viewMode === 'shop_owner'
                ? 'Store Owner view: Plain-language recommendations and weekly earnings estimates. Approve changes or keep current prices.'
                : 'Analyst view: Review fitted elasticity, projected outcomes, and saved price decisions.'}
            </p>
          </div>

          <div className="flex items-center gap-2">
            <span className={`badge-pill ${viewMode === 'shop_owner' ? 'badge-rose' : 'badge-indigo'} font-bold text-xs`}>
              {viewMode === 'shop_owner' ? '🏪 Shop Owner Mode' : '📊 Analyst Mode'}
            </span>
          </div>
        </div>

        {/* Status notice & Role helper */}
        {!isManager && (
          <div
            className="mt-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl px-4 py-2.5 text-xs font-medium"
            style={{ background: 'color-mix(in srgb, var(--accent-amber) 8%, transparent)', border: '1px solid color-mix(in srgb, var(--accent-amber) 20%, transparent)', color: 'var(--accent-amber)' }}
          >
            <div className="flex items-center gap-2">
              <Clock className="h-4 w-4 shrink-0 text-[var(--accent-amber)]" />
              <span>Signed in as <strong>{user?.name || 'Analyst'} (Read-Only)</strong>. Manager role required to approve, reject, or set prices.</span>
            </div>
            <span>Use the account menu to sign out, then sign in as a manager.</span>
          </div>
        )}
      </div>

      {/* Filter tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          className="flex items-center gap-1 rounded-xl p-1 w-fit"
          style={{ background: 'color-mix(in srgb, var(--text-primary) 5%, transparent)', border: '1px solid color-mix(in srgb, var(--text-primary) 7%, transparent)' }}
        >
          {STATUS_TABS.map(st => {
            const isActive = statusFilter === st;
            return (
              <button
                key={st}
                onClick={() => {
                  if (window.location.search) {
                    window.history.replaceState(null, '', '/approvals');
                    if (statusFilter === st) void load(st);
                  }
                  setStatusFilter(st);
                }}
                className="capitalize rounded-lg px-4 py-1.5 text-xs font-semibold transition-all"
                style={{
                  background: isActive ? 'color-mix(in srgb, var(--accent-indigo) 20%, transparent)' : 'transparent',
                  color: isActive ? 'var(--accent-indigo)' : 'var(--text-secondary)',
                  border: isActive ? '1px solid color-mix(in srgb, var(--accent-indigo) 25%, transparent)' : '1px solid transparent',
                }}
              >
                {st}
              </button>
            );
          })}
        </div>

        <div className="text-xs" style={{ color: 'var(--text-muted)' }}>
          Active Mode:{' '}
          <strong className={viewMode === 'shop_owner' ? 'text-[var(--danger-text)] font-bold' : 'text-[var(--accent-indigo)] font-bold'}>
            {viewMode === 'shop_owner' ? '🏪 Shop Owner (Simple & Weekly Profit)' : '📊 Analyst (Full Econometrics & β)'}
          </strong>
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

      {/* List */}
      {loading ? (
        <div className="space-y-4">
          {[...Array(4)].map((_, i) => (
            <div key={i} className="card-premium h-36 shimmer" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="card-premium py-16 text-center">
          <CheckCircle2 className="h-10 w-10 mx-auto mb-3 opacity-20" style={{ color: 'var(--accent-emerald)' }} />
          <p className="text-sm" style={{ color: 'var(--text-muted)' }}>
            No recommendations in the <strong style={{ color: 'var(--text-secondary)' }}>{statusFilter}</strong> queue.
          </p>
        </div>
      ) : (
        <div className="grid gap-4">
          {items.map((x) => {
            const statusM = STATUS_META[x.status] || STATUS_META.pending;
            const StatusIcon = statusM.icon;
            const currP = Number(x.current_price);
            const recP = Number(x.override_price || x.recommended_price);
            const diff = recP - currP;
            const isRaise = diff > 0.009;
            const isCut = diff < -0.009;
            const isGated = String(x.reason || '').toLowerCase().includes('action gate') ||
                            String(x.reason || '').toLowerCase().includes('non-conforming') ||
                            String(x.reason || '').toLowerCase().includes('uncertainty');
            // Reconciled directly with model counterfactual numbers:
            const expectedWeeklyRev = Math.round(Number(x.expected_revenue || 0) * 7);
            const baselineWeeklyRev = Math.round(currP * Number(x.expected_demand || 0) * 7);
            const estWeeklyExtra = (isRaise || isCut) && !isGated
              ? Math.max(0, expectedWeeklyRev - baselineWeeklyRev)
              : 0;

            return (
              <div
                key={x.id}
                className="card-premium p-6 transition-all"
              >
                <div className="flex flex-col gap-5 lg:flex-row lg:items-start lg:justify-between">
                  {/* Left: Adaptive Shop Owner vs Analyst View */}
                  {x.scenario ? (
                    <div className="space-y-3 flex-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-2 text-sm">
                        <strong>{x.sku} · Store {x.store_id}</strong>
                        <span className={`badge-pill ${statusM.badge}`}>{statusM.label}</span>
                        <span>#{x.id} · {x.created_by}</span>
                      </div>
                      <WeeklyPriceComparison scenario={x.scenario} />
                    </div>
                  ) : viewMode === 'shop_owner' ? (
                    <div className="space-y-3 max-w-2xl flex-1">
                      <div className="flex items-center gap-2.5 flex-wrap">
                        <span className="font-extrabold text-base font-mono px-2 py-0.5 rounded" style={{ background: 'var(--pill-bg)', border: '1px solid var(--border-subtle)', color: 'var(--text-primary)' }}>
                          {x.sku}
                        </span>
                        <span className="text-sm" style={{ color: 'var(--text-muted)' }}>Store {x.store_id}</span>
                        <span className={`badge-pill ${statusM.badge} flex items-center gap-1`}>
                          <StatusIcon className="h-3 w-3" />
                          {statusM.label}
                        </span>
                        {isGated ? (
                          <span className="badge-pill badge-slate text-[10px]">🛡️ Action Gated: Hold Price</span>
                        ) : isRaise ? (
                          <span className="badge-pill badge-emerald text-[10px]">✓ Low Risk (Inelastic Demand)</span>
                        ) : isCut ? (
                          <span className="badge-pill badge-amber text-[10px]">⚡ Targeted Promo (Elastic Demand)</span>
                        ) : (
                          <span className="badge-pill badge-slate text-[10px]">✓ Optimal Equilibrium</span>
                        )}
                      </div>

                      <div className="text-lg font-bold" style={{ color: 'var(--text-primary)' }}>
                        {isGated ? (
                          <span className="text-[var(--text-secondary)]">Hold shelf price (Action Gated: Inconclusive Evidence)</span>
                        ) : isRaise ? (
                          <span className="text-[var(--accent-amber)]">Raise shelf price by +{fmt(diff)}</span>
                        ) : isCut ? (
                          <span className="text-[var(--accent-emerald)]">Discount shelf price by -{fmt(-diff)}</span>
                        ) : (
                          <span className="text-[var(--text-secondary)]">Hold shelf price at current sweet spot</span>
                        )}
                        <span className="text-xs font-normal ml-2" style={{ color: 'var(--text-muted)' }}>
                          ({fmt(currP)} ➔ <strong className="text-[var(--text-primary)]">{fmt(recP)}</strong>)
                        </span>
                      </div>

                      <div className="rounded-xl p-3.5 space-y-2 text-xs" style={{ background: 'var(--pill-bg)', border: '1px solid var(--border-subtle)' }}>
                        <div className="flex items-center justify-between">
                          <span style={{ color: 'var(--text-muted)' }}>Estimated Store Weekly Impact:</span>
                          <span className="font-extrabold text-[var(--accent-emerald)]">
                            {estWeeklyExtra > 0 ? `+${fmt(estWeeklyExtra)} extra weekly earnings` : 'Optimal Baseline (Preserves Sales)'}
                          </span>
                        </div>
                        <div className="flex items-center justify-between">
                          <span style={{ color: 'var(--text-muted)' }}>Projected Customer Demand:</span>
                          <span className="font-bold" style={{ color: 'var(--text-primary)' }}>
                            {formatDemandUnits(x.expected_demand)}/day <span className="text-[10px] font-normal text-[var(--text-muted)]">(~{formatDemandUnits(Number(x.expected_demand || 0) * 7)}/wk)</span>
                          </span>
                        </div>
                        <div className="text-[11px] pt-1.5 leading-relaxed" style={{ color: 'var(--text-secondary)', borderTop: '1px solid var(--border-subtle)' }}>
                          <strong>Recommendation Summary:</strong>{' '}
                          {isGated
                            ? 'Demand elasticity for this product is statistically inconclusive or non-conforming. The system holds current shelf price to avoid risking sales.'
                            : isRaise
                            ? 'Inelastic staple demand: Customers purchase this essential item consistently. A modest price revision increases weekly gross margin with minimal drop in sales volume.'
                            : isCut
                            ? 'Price-elastic demand: Lowering shelf price captures price-conscious shoppers and unlocks volume expansion to grow total weekly revenue.'
                            : 'This SKU is currently positioned at its profit-maximizing sweet spot; maintain current shelf price.'}
                        </div>
                      </div>

                      {/* Collapsible Quant Details */}
                      <div>
                        <button
                          onClick={() => setExpandedDetails(prev => ({ ...prev, [x.id]: !prev[x.id] }))}
                          className="text-[11px] font-semibold flex items-center gap-1 transition-colors hover:underline"
                          style={{ color: 'var(--accent-rose)' }}
                        >
                          <span>{expandedDetails[x.id] ? '▲ Hide Analyst Details' : '▼ View Analyst Details & Guardrail Specs'}</span>
                        </button>

                        {expandedDetails[x.id] && (
                          <div className="mt-2 rounded-xl p-3 text-[11px] space-y-1 font-mono" style={{ background: 'var(--pill-bg)', border: '1px solid var(--border-soft)', color: 'var(--text-muted)' }}>
                            <div>Reason: {x.reason}</div>
                            <div>Objective: {x.objective} | Submitted by: {x.created_by}</div>
                          </div>
                        )}
                      </div>
                    </div>
                  ) : (
                    /* Analyst / Quant View */
                    <div className="space-y-2 max-w-2xl flex-1">
                      <div className="flex items-center gap-2.5 flex-wrap">
                        <span className="font-extrabold text-base" style={{ color: 'var(--text-primary)' }}>{x.sku}</span>
                        <span className="text-sm" style={{ color: 'var(--text-muted)' }}>· Store {x.store_id}</span>
                        <span className={`badge-pill ${statusM.badge} flex items-center gap-1`}>
                          <StatusIcon className="h-3 w-3" />
                          {statusM.label}
                        </span>
                      </div>

                      <p className="text-sm leading-relaxed" style={{ color: 'var(--text-secondary)' }}>{x.reason}</p>

                      <div className="flex flex-wrap items-center gap-3 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        <span>Submitted: <strong style={{ color: 'var(--text-secondary)' }}>{x.created_by}</strong></span>
                        <span className="opacity-30">·</span>
                        <span>Objective: <strong className="capitalize" style={{ color: 'var(--text-secondary)' }}>{x.objective}</strong></span>
                        {x.elasticity != null && (
                          <>
                            <span className="opacity-30">·</span>
                            <span>Elasticity: <strong className="font-mono" style={{ color: 'var(--danger-text)' }}>β = {Number(x.elasticity).toFixed(2)}{x.elasticity_std_error != null ? ` (±${Number(x.elasticity_std_error).toFixed(2)})` : ''}</strong></span>
                          </>
                        )}
                        {x.decided_by && (
                          <>
                            <span className="opacity-30">·</span>
                            <span>Decided by: <strong style={{ color: 'var(--text-secondary)' }}>{x.decided_by}</strong></span>
                          </>
                        )}
                      </div>
                    </div>
                  )}

                  {/* Right */}
                  <div className="flex flex-col gap-3 lg:items-end shrink-0">
                    {/* Price delta */}
                    <div className="flex flex-wrap items-baseline gap-2">
                      <span className="text-sm line-through" style={{ color: 'var(--text-muted)' }}>{fmt(x.current_price, { currency: x.scenario?.currency })}</span>
                      <span className="text-2xl font-black" style={{ color: 'var(--text-primary)' }}>
                        {fmt(x.override_price || x.recommended_price, { currency: x.scenario?.currency })}
                      </span>
                      {x.price_change_pct != null && (
                        <span className="text-xs font-semibold" style={{ color: 'var(--text-secondary)' }}>
                          ({Number(x.price_change_pct) >= 0 ? `+${x.price_change_pct}%` : `${x.price_change_pct}%`} price)
                        </span>
                      )}
                      {!x.scenario && x.lift_pct != null && (
                        <span className={`badge-pill ${Number(x.lift_pct) >= 0 ? 'badge-emerald' : 'badge-amber'}`}>
                          {Number(x.lift_pct) >= 0 ? '+' : ''}{Number(x.lift_pct).toFixed(1)}%{' '}
                          {x.objective === 'margin' ? 'Margin' : 'Rev'} Lift
                        </span>
                      )}
                    </div>

                    {!x.scenario && <div className="text-xs" style={{ color: 'var(--text-muted)' }}>
                      Expected Demand: <strong style={{ color: 'var(--text-secondary)' }}>{formatDemandUnits(x.expected_demand)}/d</strong>{' '}
                      · Revenue: <strong style={{ color: 'var(--text-secondary)' }}>{fmt(Number(x.expected_revenue || 0) * 7, { decimals: 0 })}/wk</strong>{' '}
                      <span className="text-[10px]">({fmt(x.expected_revenue)}/d)</span>
                    </div>}

                    {/* Actions */}
                    {x.status === 'pending' && isManager ? (
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        <button
                          disabled={busy === x.id}
                          onClick={() => decide(x.id, 'approved')}
                          className="btn-brand"
                        >
                          <Check className="h-3.5 w-3.5" /> Approve price
                        </button>
                        <button
                          disabled={busy === x.id}
                          onClick={() => decide(x.id, 'rejected')}
                          className="flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-bold transition-all disabled:opacity-50 hover:scale-105"
                          style={{
                            background: 'color-mix(in srgb, var(--danger-text) 10%, transparent)',
                            border: '1px solid color-mix(in srgb, var(--danger-text) 25%, transparent)',
                            color: 'var(--danger-text)',
                          }}
                        >
                          <X className="h-3.5 w-3.5" /> Keep Old Price
                        </button>
                        <div className="flex items-center gap-1.5">
                          <input
                            type="number"
                            step="0.05"
                            placeholder="Custom price"
                            value={overrides[x.id] || ''}
                            onChange={e => setOverrides(v => ({ ...v, [x.id]: e.target.value }))}
                            className="input-dark w-28 text-xs py-2"
                          />
                          <button
                            disabled={busy === x.id || !overrides[x.id]}
                            onClick={() => decide(x.id, 'overridden')}
                            className="flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-bold transition-all disabled:opacity-50"
                            style={{
                              background: 'color-mix(in srgb, var(--accent-indigo) 15%, transparent)',
                              border: '1px solid color-mix(in srgb, var(--accent-indigo) 30%, transparent)',
                              color: 'var(--danger-text)',
                            }}
                          >
                            <Edit3 className="h-3.5 w-3.5" /> Set Custom
                          </button>
                        </div>
                      </div>
                    ) : x.status !== 'pending' ? (
                      <div className="text-xs" style={{ color: 'var(--text-muted)' }}>
                        Decision saved · {x.decided_by} · {x.decided_at ? new Date(x.decided_at).toLocaleString() : 'Time unavailable'}
                      </div>
                    ) : null}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
