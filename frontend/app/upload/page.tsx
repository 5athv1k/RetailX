'use client';

import RequireAuth from '../../components/RequireAuth';
import { api, API, token } from '../../lib/api';
import { fmt } from '../../lib/currency';
import { useState, useRef, useEffect } from 'react';
import Link from 'next/link';
import {
  UploadCloud,
  FileSpreadsheet,
  CheckCircle2,
  AlertCircle,
  Download,
  Layers,
  Cpu,
  Sparkles,
  ArrowRight,
  RefreshCw,
  Database,
  AlertTriangle,
  Zap
} from 'lucide-react';

export default function UploadPage() {
  return (
    <RequireAuth>
      <UploadStudio />
    </RequireAuth>
  );
}

function UploadStudio() {
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [pipelineStep, setPipelineStep] = useState<number>(0);
  const [report, setReport] = useState<any>(null);
  const [error, setError] = useState<string>('');
  const [restoring, setRestoring] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  // quick = ingest + predict with the already-trained model (default plan);
  // full  = re-run the mining/refit pipeline (minutes).
  const [mode, setMode] = useState<'quick' | 'full'>('quick');
  const [predictions, setPredictions] = useState<{ loading: boolean; rows: any[]; recs: any[]; error?: string } | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Liveness ticker: the stepper's step 4 waits on the real backend
  // processing (minutes for large files), so show elapsed time instead of
  // looking frozen.
  useEffect(() => {
    if (!uploading) { setElapsed(0); return; }
    const t = setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [uploading]);

  const quickSteps = [
    { title: 'Validating & Parsing File Schema', desc: 'Auto-detecting date, SKU, store, price, and units columns' },
    { title: 'Data Cleaning & Normalization', desc: 'Forward-filling missing prices and removing invalid records' },
    { title: 'Ingesting & Activating Dataset', desc: 'Writing rows, quality score, and provenance in one atomic transaction' },
    { title: 'Loading the Saved Trained Model', desc: 'Reusing the joblib model already on disk — no retraining' },
    { title: 'Fitting Elasticity & Generating Predictions', desc: 'Log-log betas feed the optimizer; forecasts come from the saved model' },
  ];

  const fullSteps = [
    { title: 'Validating & Parsing File Schema', desc: 'Auto-detecting date, SKU, store, price, and units columns' },
    { title: 'Data Cleaning & Normalization', desc: 'Forward-filling missing prices and removing invalid records' },
    { title: 'Time-Series Feature Engineering', desc: 'Generating lags (t-1, t-7, t-14), rolling means, and calendar signals' },
    { title: 'Unsupervised Data Mining Engine', desc: 'Running STL decomposition, K-Means clustering & Isolation Forest' },
    { title: 'Fitting Forecast Models & Elasticity Curves', desc: 'Calibrating XGBoost ensemble and log-log panel regression' },
  ];

  const steps = mode === 'quick' ? quickSteps : fullSteps;

  function handleFileDrop(e: React.DragEvent<HTMLDivElement>) {
    e.preventDefault();
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      setFile(e.dataTransfer.files[0]);
      setError('');
    }
  }

  function handleFileSelect(e: React.ChangeEvent<HTMLInputElement>) {
    if (e.target.files && e.target.files[0]) {
      setFile(e.target.files[0]);
      setError('');
    }
  }

  async function uploadAndProcess() {
    if (!file) return;
    setUploading(true);
    setError('');
    setReport(null);
    setPredictions(null);
    setPipelineStep(1);

    const stepInterval = setInterval(() => {
      setPipelineStep((prev) => (prev < 4 ? prev + 1 : prev));
    }, 1200);

    try {
      const formData = new FormData();
      formData.append('file', file);

      const res = await api(`/dataset/upload?mode=${mode}`, {
        method: 'POST',
        body: formData,
      });

      clearInterval(stepInterval);
      setPipelineStep(5);
      setReport(res);
      loadPredictions();
    } catch (err: any) {
      clearInterval(stepInterval);
      setPipelineStep(0);
      setError(err.message || 'Error processing company dataset.');
    } finally {
      setUploading(false);
    }
  }

  // Fetch the actual predictions for the freshly-ingested dataset: a 7-day
  // forecast per SKU served by the saved model, plus the optimizer's pending
  // price recommendations. Runs right after ingest so the report shows real
  // numbers instead of only a "ready" badge. Any failure degrades to an
  // inline note — the upload itself already succeeded.
  async function loadPredictions() {
    setPredictions({ loading: true, rows: [], recs: [] });
    try {
      const [products, recs] = await Promise.all([
        api('/products?limit=100'),
        api('/recommendations?status=pending'),
      ]);
      // /products rows are sku × store; forecast the first store per SKU, max 10.
      const bySku = new Map<string, any>();
      for (const p of Array.isArray(products) ? products : []) {
        if (!bySku.has(p.sku)) bySku.set(p.sku, p);
      }
      const prods = [...bySku.values()].slice(0, 10);
      const rows = await Promise.all(
        prods.map(async (p) => {
          try {
            const f = await api('/forecast', {
              method: 'POST',
              body: JSON.stringify({ sku: p.sku, store_id: p.store_id, horizon_days: 7 }),
            });
            const days = f.forecast || [];
            if (!days.length) return { sku: p.sku, name: p.name, store_id: p.store_id };
            const avg = days.reduce((s: number, d: any) => s + d.p50, 0) / days.length;
            const lo = Math.min(...days.map((d: any) => d.p10));
            const hi = Math.max(...days.map((d: any) => d.p90));
            return { sku: p.sku, name: p.name, store_id: p.store_id, avg, lo, hi };
          } catch {
            return { sku: p.sku, name: p.name, store_id: p.store_id };
          }
        })
      );
      setPredictions({ loading: false, rows, recs: Array.isArray(recs) ? recs : [] });
    } catch (e: any) {
      setPredictions({ loading: false, rows: [], recs: [], error: e.message || 'unavailable' });
    }
  }

  async function restoreWalmartBenchmark() {
    setRestoring(true);
    try {
      await api('/dataset/switch', {
        method: 'POST',
        body: JSON.stringify({ source: 'walmart' }),
      });
      alert('Switched active dataset to Synthetic Walmart-style benchmark.');
      window.location.href = '/products';
    } catch (e: any) {
      alert(`Could not switch: ${e.message}`);
    } finally {
      setRestoring(false);
    }
  }

  async function loadM5Dataset() {
    setRestoring(true);
    try {
      await api('/dataset/switch', {
        method: 'POST',
        body: JSON.stringify({ source: 'm5' }),
      });
      alert('Switched active dataset to Real M5 Walmart Dataset (Kaggle).');
      window.location.href = '/products';
    } catch (e: any) {
      alert(`Could not switch: ${e.message}`);
    } finally {
      setRestoring(false);
    }
  }

  async function downloadTemplate() {
    // fetch + blob instead of a bare <a href>: sends the auth header, works
    // regardless of how the browser treats cross-origin `download` links, and
    // surfaces failures — a silent click gives no feedback when a download is
    // blocked or the server errors.
    try {
      const r = await fetch(`${API}/dataset/template-csv`, {
        headers: token() ? { Authorization: `Bearer ${token()}` } : {},
      });
      if (!r.ok) throw new Error(`server responded ${r.status}`);
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'retail_company_sales_template.csv';
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch (e: any) {
      alert(`Could not download the CSV template: ${e.message || e}`);
    }
  }

  return (
    <div className="space-y-8 max-w-5xl mx-auto">
      {/* Header */}
      <div className="border-b border-[var(--border-subtle)]/80 pb-6 flex flex-col md:flex-row md:items-end md:justify-between gap-4">
        <div>
          <div className="flex items-center gap-1.5 text-xs font-semibold text-[var(--accent-indigo)] uppercase tracking-wider mb-1">
            <Sparkles className="h-4 w-4" />
            <span>Custom Company Ingestion Studio</span>
          </div>
          <h1 className="section-title text-[var(--text-primary)]">
            Upload Company Dataset
          </h1>
          <p className="mt-1 text-sm text-[var(--text-muted)] max-w-2xl">
            Upload your company transaction history (CSV/Excel). <b>Quick Predict</b> (default) ingests the file and generates forecasts &amp; pricing predictions
            with the trained model that is already saved — seconds, no retraining. <b>Full Training</b> optionally re-runs the mining pipeline (K-Means, Isolation Forest,
            backtests) and refits every model — minutes.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={downloadTemplate}
            className="flex items-center gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--pill-bg)] px-3.5 py-2.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--pill-bg)] shadow-sm transition-all"
          >
            <Download className="h-4 w-4 text-[var(--accent-indigo)]" />
            <span>Download CSV Template</span>
          </button>
          <button
            disabled={restoring || uploading}
            onClick={restoreWalmartBenchmark}
            title={uploading ? 'Wait for the current upload to finish, then restore the benchmark' : 'Switch the active dataset to the Synthetic Walmart-style benchmark'}
            className="flex items-center gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--pill-bg)] px-3.5 py-2.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--pill-bg)] shadow-sm transition-all disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 text-[var(--text-muted)] ${restoring ? 'animate-spin' : ''}`} />
            <span>Synthetic Benchmark</span>
          </button>
          <button
            disabled={restoring || uploading}
            onClick={loadM5Dataset}
            title="Load Real M5 Walmart Kaggle Dataset with 842k daily sales and SNAP promo calendars"
            className="flex items-center gap-2 rounded-xl border border-[var(--border-soft)] bg-[var(--pill-bg)] px-3.5 py-2.5 text-xs font-semibold text-[var(--accent-emerald)] hover:bg-[var(--pill-bg)] shadow-sm transition-all disabled:opacity-50"
          >
            <Database className="h-4 w-4 text-[var(--accent-emerald)]" />
            <span>Real M5 Dataset (Kaggle)</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-[var(--border-soft)] bg-[var(--pill-bg)] p-4 text-sm text-[var(--danger-text)] flex items-start gap-2.5">
          <AlertCircle className="h-5 w-5 text-[var(--danger-text)] shrink-0 mt-0.5" />
          <div>
            <div className="font-semibold">Dataset Processing Failed</div>
            <div className="text-xs text-[var(--danger-text)] mt-0.5">{error}</div>
          </div>
        </div>
      )}

      {/* Main Upload Dropzone */}
      {!report && (
        <div className="card-premium p-8 space-y-6">
          <div
            onDragOver={(e) => e.preventDefault()}
            onDrop={handleFileDrop}
            onClick={() => fileInputRef.current?.click()}
            className="border-2 border-dashed border-[var(--border-soft)] rounded-2xl p-10 text-center hover:border-[var(--border-soft)] hover:bg-[var(--pill-bg)] transition-all cursor-pointer group"
          >
            <input
              type="file"
              ref={fileInputRef}
              onChange={handleFileSelect}
              accept=".csv,.xlsx,.xls"
              className="hidden"
            />
            <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-[var(--pill-bg)] text-[var(--accent-indigo)] border border-[var(--border-soft)] group-hover:scale-105 transition-transform">
              <UploadCloud className="h-8 w-8" />
            </div>
            <h3 className="text-base font-bold text-[var(--text-primary)] mt-4">
              {file ? file.name : 'Click to select or drag and drop your company dataset'}
            </h3>
            <p className="text-xs text-[var(--text-muted)] mt-1 max-w-md mx-auto">
              Supports CSV or Excel files with required columns <code>date</code>, <code>sku</code>, <code>store_id</code>, <code>units_sold</code>, <code>price</code> and optional <code>cost</code>, <code>promo</code>, <code>competitor_price</code>, <code>stock</code>, <code>basket_id</code> — full synonym list below.
            </p>
            {file && (
              <div className="mt-3 inline-flex items-center gap-1.5 rounded-full badge-pill badge-emerald">
                <CheckCircle2 className="h-3.5 w-3.5" />
                <span>Ready: {(file.size / 1024).toFixed(1)} KB</span>
              </div>
            )}
          </div>

          {/* Prediction mode: quick = ingest + use the saved model (the plan);
              full = re-run mining & refit (the old pipeline, kept as opt-in) */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <button
              type="button"
              disabled={uploading || restoring}
              onClick={() => setMode('quick')}
              className={`text-left rounded-xl border p-4 transition-all disabled:opacity-50 ${
                mode === 'quick'
                  ? 'border-[var(--border-soft)] bg-[var(--pill-bg)] shadow-sm'
                  : 'border-[var(--border-subtle)] bg-[var(--pill-bg)] hover:border-[var(--border-soft)]'
              }`}
            >
              <div className="flex items-center gap-2 text-xs font-bold text-[var(--text-primary)]">
                <Zap className={`h-4 w-4 ${mode === 'quick' ? 'text-[var(--accent-indigo)]' : 'text-[var(--text-muted)]'}`} />
                <span>Quick Predict — use the saved trained model</span>
              </div>
              <div className="text-[11px] text-[var(--text-muted)] mt-1">
                Ingest the csv and predict with the model already trained and stored as a joblib artifact. Seconds — no retraining.
              </div>
            </button>
            <button
              type="button"
              disabled={uploading || restoring}
              onClick={() => setMode('full')}
              className={`text-left rounded-xl border p-4 transition-all disabled:opacity-50 ${
                mode === 'full'
                  ? 'border-[var(--border-soft)] bg-[var(--pill-bg)] shadow-sm'
                  : 'border-[var(--border-subtle)] bg-[var(--pill-bg)] hover:border-[var(--border-soft)]'
              }`}
            >
              <div className="flex items-center gap-2 text-xs font-bold text-[var(--text-primary)]">
                <Cpu className={`h-4 w-4 ${mode === 'full' ? 'text-[var(--accent-indigo)]' : 'text-[var(--text-muted)]'}`} />
                <span>Full Training — mine &amp; refit everything</span>
              </div>
              <div className="text-[11px] text-[var(--text-muted)] mt-1">
                Re-runs STL, K-Means, Isolation Forest, Apriori, backtests and retrains the models from this data. Minutes.
              </div>
            </button>
          </div>

          {/* Action Button */}
          <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
            <div className="min-w-0 flex-1 text-xs text-[var(--text-muted)]">
              Auto-schema detection will match synonyms like <code>sales_units</code>, <code>unit_price</code>, <code>trans_date</code>.
            </div>
            <button
              disabled={!file || uploading || restoring}
              onClick={uploadAndProcess}
              className="btn-brand"
            >
              <span>
                {uploading
                  ? mode === 'quick'
                    ? 'Ingesting & Predicting…'
                    : 'Processing Dataset Pipeline…'
                  : mode === 'quick'
                  ? 'Upload & Predict with Saved Model'
                  : 'Upload & Run Full Training'}
              </span>
              <ArrowRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}

      {/* Live Pipeline Stepper */}
      {uploading && (
        <div className="card-premium p-6 space-y-4">
          <h3 className="font-bold text-sm text-[var(--text-primary)] flex items-center gap-2">
            <Cpu className="h-4 w-4 text-[var(--accent-indigo)] animate-spin" />
            <span>
              {mode === 'quick'
                ? 'Ingesting Dataset & Loading the Saved Model'
                : 'Executing End-to-End Retail Intelligence Pipeline'}
            </span>
          </h3>
          <div className="space-y-3">
            {steps.map((st, i) => {
              const active = pipelineStep === i + 1;
              const done = pipelineStep > i + 1;
              return (
                <div
                  key={i}
                  className={`flex items-center gap-3.5 p-3 rounded-xl border transition-all ${
                    done
                      ? 'border-[var(--border-soft)] bg-[var(--pill-bg)] text-[var(--accent-emerald)]'
                      : active
                      ? 'border-[var(--border-soft)] bg-[var(--pill-bg)] shadow-sm text-[var(--danger-text)]'
                      : 'border-[var(--border-subtle)] text-[var(--text-muted)] opacity-60'
                  }`}
                >
                  <div
                    className={`flex h-7 w-7 items-center justify-center rounded-lg text-xs font-bold ${
                      done
                        ? 'workspace-mode-active'
                        : active
                        ? 'workspace-mode-active animate-pulse'
                        : 'bg-white/10 text-[var(--text-secondary)]'
                    }`}
                  >
                    {done ? '✓' : i + 1}
                  </div>
                  <div className="flex-1">
                    <div className="text-xs font-bold">{st.title}</div>
                    <div className="text-[11px] text-[var(--text-muted)]">{st.desc}</div>
                    {active && (
                      <div className="mt-1 text-[11px] font-semibold text-[var(--accent-indigo)]">
                        Working… {elapsed >= 60 && `${Math.floor(elapsed / 60)}m `}{elapsed % 60}s elapsed
                        {' '}· processing runs on the server, so you can keep browsing this app.
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Success Ingestion Summary Report */}
      {report && (
        <div className="card-premium p-6 card-glow space-y-6 animate-in fade-in zoom-in-95 duration-200">
          <div className="flex items-center justify-between border-b border-[var(--border-soft)] pb-4">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--accent-emerald)] text-[var(--accent-emerald)]">
                <CheckCircle2 className="h-6 w-6" />
              </div>
              <div>
                <h3 className="font-extrabold text-[var(--text-primary)] text-lg">
                  {report.training_mode === 'quick'
                    ? 'Dataset Ingested — Predictions Ready'
                    : 'Dataset Successfully Ingested & Models Calibrated'}
                </h3>
                <p className="text-xs text-[var(--text-muted)] mt-0.5">
                  {report.training_mode === 'quick'
                    ? 'Your company transactions are loaded and forecasts/pricing now run on the trained model already saved — no retraining was needed.'
                    : 'Your company transactions are now loaded into the active decision pipeline.'}
                </p>
              </div>
            </div>
            <span className="badge-pill badge-emerald">Ready for Forecasting</span>
          </div>

          {/* Stats Grid */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--pill-bg)] p-4">
              <div className="text-[11px] font-semibold text-[var(--text-muted)] uppercase">Transactions</div>
              <div className="text-2xl font-black text-[var(--text-primary)] mt-0.5">
                {report.rows_ingested?.toLocaleString()}
              </div>
              <div className="text-[10px] text-[var(--text-muted)] mt-1">Normalized sales rows</div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--pill-bg)] p-4">
              <div className="text-[11px] font-semibold text-[var(--text-muted)] uppercase">Product SKUs</div>
              <div className="text-2xl font-black text-[var(--text-primary)] mt-0.5">
                {report.skus_count}
              </div>
              <div className="text-[10px] text-[var(--text-muted)] mt-1">
                {report.training_mode === 'quick'
                  ? 'Single group until Full Training runs K-Means'
                  : `Classified in ${report.clusters_assigned ?? '—'} cluster${report.clusters_assigned === 1 ? '' : 's'}`}
              </div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--pill-bg)] p-4">
              <div className="text-[11px] font-semibold text-[var(--text-muted)] uppercase">Stores / Hubs</div>
              <div className="text-2xl font-black text-[var(--text-primary)] mt-0.5">
                {report.stores_count}
              </div>
              <div className="text-[10px] text-[var(--text-muted)] mt-1">Geographic nodes</div>
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--pill-bg)] p-4">
              <div className="text-[11px] font-semibold text-[var(--text-muted)] uppercase">Anomalies Filtered</div>
              <div className="text-2xl font-black text-[var(--accent-violet)] mt-0.5">
                {report.anomalies_detected ?? '—'}
              </div>
              <div className="text-[10px] text-[var(--text-muted)] mt-1">
                {report.training_mode === 'quick'
                  ? 'Isolation Forest scan skipped (Full Training scans)'
                  : 'Isolation Forest flags'}
              </div>
            </div>
          </div>

          {/* Live predictions served by the saved model — the actual output
              for this uploaded file: next-7-day demand forecast per SKU plus
              the optimizer's price recommendations. */}
          {predictions && (
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--pill-bg)] p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-sm font-extrabold text-[var(--text-primary)]">
                  <Sparkles className="h-4 w-4 text-[var(--accent-indigo)]" />
                  <span>Predictions for this dataset</span>
                  {report.model_version && (
                    <span className="badge-pill badge-indigo">
                      model artifact {report.model_version}
                    </span>
                  )}
                </div>
                {predictions.loading && (
                  <span className="text-[11px] font-semibold text-[var(--accent-indigo)] animate-pulse">
                    Running forecasts &amp; pricing with the saved model…
                  </span>
                )}
              </div>

              {predictions.error && (
                <div className="text-xs text-[var(--danger-text)]">
                  Predictions could not be loaded right now: {predictions.error}
                </div>
              )}

              {!predictions.loading && predictions.rows.length > 0 && (
                <div>
                  <div className="text-[11px] font-bold text-[var(--text-primary)] mb-1.5">
                    Demand forecast — next 7 days (saved model, p50 with p10–p90 band)
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="text-[10px] uppercase tracking-wide text-[var(--text-muted)] border-b border-[var(--border-subtle)]">
                          <th className="py-2 pr-3">SKU</th>
                          <th className="py-2 pr-3">Product</th>
                          <th className="py-2 pr-3">Store</th>
                          <th className="py-2 pr-3 text-right">Avg units/day</th>
                          <th className="py-2 text-right">Band (p10–p90)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {predictions.rows.map((r) => (
                          <tr key={r.sku} className="border-b border-[var(--border-subtle)] last:border-0">
                            <td className="py-2 pr-3 font-bold text-[var(--text-primary)]">{r.sku}</td>
                            <td className="py-2 pr-3 text-[var(--text-secondary)]">{r.name}</td>
                            <td className="py-2 pr-3 text-[var(--text-muted)]">{r.store_id}</td>
                            <td className="py-2 pr-3 text-right font-bold text-[var(--text-primary)]">
                              {r.avg != null ? r.avg.toFixed(1) : '—'}
                            </td>
                            <td className="py-2 text-right text-[var(--text-muted)]">
                              {r.lo != null ? `${r.lo.toFixed(1)} – ${r.hi.toFixed(1)}` : '—'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {!predictions.loading && (
                <div>
                  <div className="text-[11px] font-bold text-[var(--text-primary)] mb-1.5">
                    Price recommendations ready for review ({predictions.recs.length})
                  </div>
                  {predictions.recs.length > 0 ? (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead>
                          <tr className="text-[10px] uppercase tracking-wide text-[var(--text-muted)] border-b border-[var(--border-subtle)]">
                            <th className="py-2 pr-3">SKU</th>
                            <th className="py-2 pr-3 text-right">Current</th>
                            <th className="py-2 pr-3 text-right">Recommended</th>
                            <th className="py-2 pr-3 text-right">Change</th>
                            <th className="py-2 text-right">Expected revenue lift</th>
                          </tr>
                        </thead>
                        <tbody>
                          {predictions.recs.slice(0, 10).map((r: any) => {
                            const cur = Number(r.current_price);
                            const rec = Number(r.recommended_price);
                            const chg = cur > 0 ? ((rec - cur) / cur) * 100 : null;
                            const lift = Number(r.lift_pct);
                            return (
                              <tr key={`${r.sku}-${r.store_id ?? ''}`} className="border-b border-[var(--border-subtle)] last:border-0">
                                <td className="py-2 pr-3 font-bold text-[var(--text-primary)]">{r.sku}</td>
                                <td className="py-2 pr-3 text-right text-[var(--text-secondary)]">{fmt(cur)}</td>
                                <td className="py-2 pr-3 text-right font-bold text-[var(--text-primary)]">{fmt(rec)}</td>
                                <td className={`py-2 pr-3 text-right font-semibold ${chg == null ? 'text-[var(--text-muted)]' : chg > 0 ? 'text-[var(--accent-indigo)]' : 'text-[var(--text-secondary)]'}`}>
                                  {chg == null ? '—' : `${chg > 0 ? '▲ +' : chg < 0 ? '▼ ' : ''}${chg.toFixed(1)}%`}
                                </td>
                                <td className={`py-2 text-right font-bold ${Number.isFinite(lift) && lift > 0 ? 'text-[var(--accent-emerald)]' : 'text-[var(--text-muted)]'}`}>
                                  {Number.isFinite(lift) ? `+${lift.toFixed(1)}%` : '—'}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <div className="text-xs text-[var(--text-muted)]">
                      No pending recommendations — review or regenerate them from the Approvals page.
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {report.warnings && report.warnings.length > 0 && (
            <div className="rounded-xl border border-[var(--border-soft)] bg-[var(--pill-bg)] p-4 space-y-2">
              <div className="flex items-center gap-2 text-xs font-bold text-[var(--accent-amber)]">
                <AlertTriangle className="h-4 w-4 text-[var(--accent-amber)] shrink-0" />
                <span>Ingestion Warnings &amp; Modeling Assumptions:</span>
              </div>
              <ul className="list-disc list-inside text-xs text-[var(--accent-amber)] space-y-1 pl-1">
                {report.warnings.map((w: string, idx: number) => (
                  <li key={idx}>{w}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="p-4 rounded-xl bg-[var(--pill-bg)] border border-[var(--border-soft)] flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <div className="text-xs font-bold text-[var(--text-primary)]">Active Date Range: {report.date_range}</div>
              <div className="text-xs text-[var(--accent-indigo)] mt-0.5">
                {report.training_mode === 'quick'
                  ? 'XGBoost forecasts run on the saved trained model; the log-log elasticity optimizer is fitted for your company SKUs.'
                  : 'XGBoost forecasting and log-log elasticity optimizer are ready to run on your company SKUs.'}
              </div>
              {report.model_version && (
                <div className="text-[11px] text-[var(--accent-indigo)] mt-1 font-semibold">
                  Model artifact {report.model_version} ·{' '}
                  {report.training_mode === 'quick' ? 'reused (no retraining)' : 'retrained & saved on this upload'}
                </div>
              )}
            </div>
            <Link
              href="/products"
              className="btn-ghost shrink-0"
            >
              <span>Explore Company Demand & Pricing →</span>
            </Link>
          </div>
        </div>
      )}

      {/* Dataset Schema Guide for Reference */}
      <div className="card-premium p-6 space-y-4">
        <h3 className="font-bold text-sm text-[var(--text-primary)]">Supported Dataset Schema & Column Synonyms</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[var(--border-subtle)] text-[var(--text-muted)] font-semibold uppercase">
                <th className="py-2.5 px-3">Field</th>
                <th className="py-2.5 px-3">Required?</th>
                <th className="py-2.5 px-3">Supported Synonyms</th>
                <th className="py-2.5 px-3">Description</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-[var(--text-secondary)]">
              <tr>
                <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">date</td>
                <td className="py-2.5 px-3 text-[var(--accent-emerald)] font-bold">Yes</td>
                <td className="py-2.5 px-3"><code>sale_date, timestamp, trans_date</code></td>
                <td className="py-2.5 px-3">Transaction date (YYYY-MM-DD or DD-MM-YYYY)</td>
              </tr>
              <tr>
                <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">sku</td>
                <td className="py-2.5 px-3 text-[var(--accent-emerald)] font-bold">Yes</td>
                <td className="py-2.5 px-3"><code>product_id, item_id, item, product</code></td>
                <td className="py-2.5 px-3">Unique item SKU code or identifier</td>
              </tr>
              <tr>
                <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">store_id</td>
                <td className="py-2.5 px-3 text-[var(--accent-emerald)] font-bold">Yes</td>
                <td className="py-2.5 px-3"><code>store, branch, location_id</code></td>
                <td className="py-2.5 px-3">Numeric store or distribution branch ID</td>
              </tr>
              <tr>
                <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">units_sold</td>
                <td className="py-2.5 px-3 text-[var(--accent-emerald)] font-bold">Yes</td>
                <td className="py-2.5 px-3"><code>units, quantity, qty, sales_units</code></td>
                <td className="py-2.5 px-3">Number of units sold on that day</td>
              </tr>
              <tr>
                <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">price</td>
                <td className="py-2.5 px-3 text-[var(--accent-emerald)] font-bold">Yes</td>
                <td className="py-2.5 px-3"><code>unit_price, selling_price</code></td>
                <td className="py-2.5 px-3">Realized unit selling price</td>
              </tr>
              <tr>
                <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">cost</td>
                <td className="py-2.5 px-3 text-[var(--text-muted)]">Optional</td>
                <td className="py-2.5 px-3"><code>unit_cost, base_cost</code></td>
                <td className="py-2.5 px-3">Wholesale cost. <b>Defaults to 60% of price if omitted</b> — the resulting warning is shown after ingest.</td>
              </tr>
              <tr>
                <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">promo</td>
                <td className="py-2.5 px-3 text-[var(--text-muted)]">Optional</td>
                <td className="py-2.5 px-3"><code>is_promo, promotion, discount_flag</code></td>
                <td className="py-2.5 px-3">Promotion flag (0/1). Defaults to 0 when omitted.</td>
              </tr>
              <tr>
                <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">competitor_price</td>
                <td className="py-2.5 px-3 text-[var(--text-muted)]">Optional</td>
                <td className="py-2.5 px-3"><code>comp_price</code></td>
                <td className="py-2.5 px-3">Competitor shelf price. Defaults to your own price when omitted.</td>
              </tr>
              <tr>
                <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">inventory</td>
                <td className="py-2.5 px-3 text-[var(--text-muted)]">Optional</td>
                <td className="py-2.5 px-3"><code>stock, stock_level, stock_on_hand</code></td>
                <td className="py-2.5 px-3">Units on hand; drives the optimizer&apos;s demand cap and the catalog buffer badge.</td>
              </tr>
              <tr>
                <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">basket_id</td>
                <td className="py-2.5 px-3 text-[var(--text-muted)]">Optional</td>
                <td className="py-2.5 px-3"><code>transaction_id, invoice_no, order_id, receipt_id, trans_id</code></td>
                <td className="py-2.5 px-3">Transaction identifier. When present, Apriori mines <b>real</b> baskets; when omitted, rules are reconstructed from store-day demand.</td>
              </tr>
              <tr>
                <td className="py-2.5 px-3 font-semibold text-[var(--text-primary)]">holiday, temp</td>
                <td className="py-2.5 px-3 text-[var(--text-muted)]">Optional</td>
                <td className="py-2.5 px-3"><code>is_holiday, temperature</code></td>
                <td className="py-2.5 px-3">Calendar/macro features used as XGBoost inputs. Default 0 and 24.0 respectively.</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p className="text-[11px] text-[var(--text-muted)]">
          Anything not listed is ignored. After ingest, any defaults that were applied — including the 60% cost
          assumption — are listed verbatim in the <b>Ingestion Warnings</b> panel on this page.
        </p>
      </div>
    </div>
  );
}
