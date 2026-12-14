'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import {
  UploadCloud,
  ChevronDown,
  Zap,
  LayoutDashboard,
  Package,
  CheckSquare,
  Database,
  FlaskConical,
  LogOut,
  User,
  Check,
  X,
  Sun,
  Moon
} from 'lucide-react';

const NAV_LINKS = [
  { href: '/',         label: 'Dashboard',    icon: LayoutDashboard },
  { href: '/products', label: 'Catalog',      icon: Package,        match: (p: string) => p.startsWith('/products') },
  { href: '/approvals',label: 'Approvals',    icon: CheckSquare },
  { href: '/upload',   label: 'Upload',icon: UploadCloud },
  { href: '/mining',   label: 'Mining',  icon: FlaskConical },
];

export default function Navbar() {
  const pathname = usePathname();
  const [user, setUser] = useState<any>(null);
  const canManageDatasets = user?.role === 'manager';
  const [dataset, setDataset] = useState<any>(null);
  const [pendingCount, setPendingCount] = useState<number>(0);
  const [switching, setSwitching] = useState(false);
  const [showDatasetMenu, setShowDatasetMenu] = useState(false);
  const [showUserMenu, setShowUserMenu] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [theme, setTheme] = useState<'dark' | 'light'>('dark');
  const [viewMode, setViewMode] = useState<'shop_owner' | 'analyst'>('shop_owner');

  useEffect(() => {
    setTheme((document.documentElement.getAttribute('data-theme') as 'dark' | 'light') || 'dark');
    const saved = localStorage.getItem('retailx_view_mode') as 'shop_owner' | 'analyst';
    if (saved) setViewMode(saved);

    const onModeChange = (e: any) => {
      if (e.detail && (e.detail === 'shop_owner' || e.detail === 'analyst')) {
        setViewMode(e.detail);
      }
    };
    window.addEventListener('retailx-view-mode-change', onModeChange);
    return () => window.removeEventListener('retailx-view-mode-change', onModeChange);
  }, []);

  function toggleTheme() {
    const next = theme === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('retailx-theme', next);
    setTheme(next);
  }

  function handleModeChange(mode: 'shop_owner' | 'analyst') {
    localStorage.setItem('retailx_view_mode', mode);
    setViewMode(mode);
    window.dispatchEvent(new CustomEvent('retailx-view-mode-change', { detail: mode }));
  }

  async function loadMeta() {
    try {
      const u = JSON.parse(localStorage.getItem('retailiq_user') || 'null');
      setUser(u);
      if (u) {
        const ds = await api('/dataset/current');
        setDataset(ds);
        if (ds) {
          localStorage.setItem('retailx_dataset', JSON.stringify(ds));
          const curr = ds.currency || (ds.active_dataset === 'm5' ? 'USD' : 'INR');
          localStorage.setItem('retailx_currency', curr);
        }
        const kpis = await api('/kpis');
        setPendingCount(kpis.pending_price_changes || 0);
      }
    } catch { /* not logged in */ }
  }

  useEffect(() => {
    loadMeta();
  }, [pathname]);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 10);
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  async function switchDataset(source: 'walmart' | 'company' | 'm5') {
    setSwitching(true);
    setShowDatasetMenu(false);
    try {
      const res = await api('/dataset/switch', { method: 'POST', body: JSON.stringify({ source }) });
      if (res?.currency) {
        localStorage.setItem('retailx_currency', res.currency);
      } else if (source === 'm5') {
        localStorage.setItem('retailx_currency', 'USD');
      } else {
        localStorage.setItem('retailx_currency', 'INR');
      }
      await loadMeta();
      window.location.reload();
    } catch (e: any) {
      alert(`Could not switch dataset: ${e.message}`);
    } finally {
      setSwitching(false);
    }
  }

  function logout() {
    localStorage.removeItem('retailiq_token');
    localStorage.removeItem('retailiq_user');
  }

  return (
    <header
      className="sticky top-0 z-50 transition-all duration-300"
      style={{
        background: scrolled
          ? 'var(--nav-bg-scrolled)'
          : 'var(--nav-bg)',
        backdropFilter: 'blur(20px)',
        WebkitBackdropFilter: 'blur(20px)',
        borderBottom: '1px solid var(--nav-border)',
        boxShadow: scrolled ? 'var(--nav-shadow)' : 'none',
      }}
    >
      <div className="workspace-nav mx-auto max-w-7xl px-4 sm:px-6">

        {/* Brand */}
        <div className="flex min-w-0 items-center gap-3">
          <Link href="/" className="flex items-center gap-2.5 group">
            <div className="brand-mark flex h-9 w-9 shrink-0 items-center justify-center">
              <Zap className="h-4 w-4" strokeWidth={2.5} aria-hidden="true" />
            </div>
            <span className="display-type text-lg font-semibold tracking-tight">RetailX</span>
          </Link>

          {/* Dataset pill */}
          {dataset && (
            <div className="relative hidden min-w-0 md:block">
              <button
                aria-expanded={canManageDatasets ? showDatasetMenu : undefined}
                disabled={!canManageDatasets}
                onClick={() => setShowDatasetMenu(!showDatasetMenu)}
                className="flex w-full min-w-0 items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-all"
                style={{
                  background: 'var(--pill-bg)',
                  border: '1px solid var(--pill-border)',
                  color: 'var(--text-secondary)',
                }}
              >
                <span
                  className="h-2 w-2 shrink-0 rounded-full"
                  style={{
                    background: dataset.active_dataset === 'walmart'
                      ? 'var(--accent-emerald)'
                      : 'var(--accent-violet)',
                    boxShadow: dataset.active_dataset === 'walmart'
                      ? '0 0 6px color-mix(in srgb, var(--accent-indigo) 60%, transparent)'
                      : '0 0 6px color-mix(in srgb, var(--text-muted) 60%, transparent)',
                  }}
                />
                <span className="truncate max-w-[150px] 2xl:max-w-[200px] font-semibold" title={dataset.name} style={{ color: 'var(--text-primary)' }}>
                  {dataset.active_dataset === 'walmart' ? 'Synthetic Walmart-style benchmark' : dataset.name}
                </span>
                {canManageDatasets && <ChevronDown className="h-3.5 w-3.5 shrink-0 opacity-50" />}
              </button>

              {canManageDatasets && showDatasetMenu && (
                <>
                  <div className="fixed inset-0 z-40" onClick={() => setShowDatasetMenu(false)} />
                  <div
                    className="absolute left-0 mt-2 w-72 rounded-xl p-2 z-50"
                    style={{
                      background: 'var(--menu-bg)',
                      border: '1px solid var(--menu-border)',
                      boxShadow: 'var(--menu-shadow)',
                      backdropFilter: 'blur(20px)',
                    }}
                  >
                    <div className="px-3 py-1.5 text-[10px] font-bold uppercase tracking-widest" style={{ color: 'var(--text-muted)' }}>
                      Active Dataset
                    </div>
                    <button
                      disabled={switching}
                      onClick={() => switchDataset('walmart')}
                      className="w-full text-left rounded-full px-3 py-2 text-xs flex items-center justify-between transition-colors"
                      style={{
                        background: dataset.active_dataset === 'walmart' ? 'var(--nav-active-bg)' : 'transparent',
                        color: dataset.active_dataset === 'walmart' ? 'var(--nav-active-text)' : 'var(--text-secondary)',
                      }}
                      onMouseEnter={e => (e.currentTarget.style.background = 'var(--hover-bg)')}
                      onMouseLeave={e => (e.currentTarget.style.background = dataset.active_dataset === 'walmart' ? 'var(--nav-active-bg)' : 'transparent')}
                    >
                      <div>
                        <div className="font-semibold" style={{ color: 'var(--text-primary)' }}>Synthetic Benchmark (Oracle)</div>
                        <div className="text-[10px] mt-0.5" style={{ color: 'var(--text-muted)' }}>100k generated rows · 10 SKUs · Lab Validation</div>
                      </div>
                      {dataset.active_dataset === 'walmart' && <Check className="h-3.5 w-3.5" style={{ color: 'var(--icon-accent)' }} />}
                    </button>

                    <button
                      disabled={switching}
                      onClick={() => switchDataset('m5')}
                      className="w-full text-left rounded-full px-3 py-2 text-xs flex items-center justify-between transition-colors mt-1"
                      style={{
                        background: dataset.active_dataset === 'm5' ? 'var(--nav-active-bg)' : 'transparent',
                        color: dataset.active_dataset === 'm5' ? 'var(--nav-active-text)' : 'var(--text-secondary)',
                      }}
                      onMouseEnter={e => (e.currentTarget.style.background = 'var(--hover-bg)')}
                      onMouseLeave={e => (e.currentTarget.style.background = dataset.active_dataset === 'm5' ? 'var(--nav-active-bg)' : 'transparent')}
                    >
                      <div>
                        <div className="font-semibold flex items-center gap-1.5" style={{ color: 'var(--text-primary)' }}>
                          <span>Real M5 Walmart (Kaggle)</span>
                          <span className="badge-pill badge-emerald text-[9px] py-0 px-1 font-bold">REAL DATA</span>
                        </div>
                        <div className="text-[10px] mt-0.5" style={{ color: 'var(--text-muted)' }}>842k real sales · 10 Stores · SNAP Promo Calendars</div>
                      </div>
                      {dataset.active_dataset === 'm5' && <Check className="h-3.5 w-3.5" style={{ color: 'var(--icon-accent)' }} />}
                    </button>
                    <div className="my-1" style={{ height: 1, background: 'var(--border-subtle)' }} />
                    <Link
                      href="/upload"
                      onClick={() => setShowDatasetMenu(false)}
                      className="w-full text-left rounded-lg px-3 py-2.5 text-xs flex items-center gap-2 transition-colors"
                      style={{ color: 'var(--text-secondary)' }}
                      onMouseEnter={e => (e.currentTarget.style.background = 'var(--hover-bg)')}
                      onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
                    >
                      <UploadCloud className="h-4 w-4" style={{ color: 'var(--icon-accent)' }} />
                      <span>Upload Custom Company Dataset…</span>
                    </Link>
                  </div>
                </>
              )}
            </div>
          )}
        </div>

        {/* Nav links */}
        <nav aria-label="Workspace" className="workspace-links flex items-center gap-1">
          {NAV_LINKS.filter(({ href }) => href !== "/upload" || canManageDatasets).map(({ href, label, icon: Icon, match }) => {
            const isActive = match ? match(pathname) : pathname === href;
            return (
              <Link
                key={href}
                href={href}
                aria-current={isActive ? 'page' : undefined}
                className="relative flex items-center gap-1.5 rounded-full px-3 py-2 text-xs font-medium transition-all duration-150"
                style={{
                  background: isActive ? 'var(--nav-active-bg)' : 'transparent',
                  color: isActive ? 'var(--nav-active-text)' : 'var(--text-secondary)',
                  border: isActive ? '1px solid var(--nav-active-border)' : '1px solid transparent',
                }}
                onMouseEnter={e => { if (!isActive) { e.currentTarget.style.background = 'var(--hover-bg)'; e.currentTarget.style.color = 'var(--text-primary)'; } }}
                onMouseLeave={e => { if (!isActive) { e.currentTarget.style.background = 'transparent'; e.currentTarget.style.color = 'var(--text-secondary)'; } }}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                <span className="whitespace-nowrap">{label}</span>
                {label === 'Approvals' && pendingCount > 0 && (
                  <span
                    className="ml-0.5 min-w-[18px] h-[18px] flex items-center justify-center rounded-full text-[10px] font-black text-white"
                    style={{ background: 'var(--brand-from)', color: 'var(--action-text)' }}
                  >
                    {pendingCount}
                  </span>
                )}
              </Link>
            );
          })}
        </nav>

        {/* Theme toggle + user pill */}
        <div className="workspace-account flex min-w-0 items-center gap-2">
          {/* Single Global View Mode Segmented Control (Shop Owner vs Analyst) */}
          <div
            className="workspace-mode flex items-center rounded-full p-1"
            style={{ background: 'var(--pill-bg)', border: '1px solid var(--pill-border)' }}
          >
            <button
              type="button"
              aria-pressed={viewMode === 'shop_owner'}
              onClick={() => handleModeChange('shop_owner')}
              className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition-all ${
                viewMode === 'shop_owner'
                  ? 'workspace-mode-active'
                  : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
              }`}
              title="Shop Owner View: Plain-language recommendations and simple approvals"
            >
              <span>Owner</span>
            </button>
            <button
              type="button"
              aria-pressed={viewMode === 'analyst'}
              onClick={() => handleModeChange('analyst')}
              className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition-all ${
                viewMode === 'analyst'
                  ? 'workspace-mode-active'
                  : 'text-[var(--text-muted)] hover:text-[var(--text-primary)]'
              }`}
              title="Analyst View: Statistical models, elasticity, and full econometrics"
            >
              <span>Analyst</span>
            </button>
          </div>

          <button
            onClick={toggleTheme}
            aria-label="Toggle dark or light mode"
            title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg transition-all hover:scale-105"
            style={{ background: 'var(--pill-bg)', border: '1px solid var(--pill-border)', color: 'var(--text-secondary)' }}
          >
            {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
          {user && (
            <div className="relative min-w-0">
              <button
                aria-label="Account menu"
                aria-expanded={showUserMenu}
                onClick={() => setShowUserMenu(!showUserMenu)}
                className="flex min-w-0 items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-all"
                style={{
                  background: 'var(--pill-bg)',
                  border: '1px solid var(--pill-border)',
                  color: 'var(--text-primary)',
                }}
              >
                <div
                  className="h-6 w-6 rounded-lg flex items-center justify-center text-[10px] font-black shrink-0"
                  style={{ background: 'var(--brand-from)', color: 'var(--action-text)' }}
                >
                  {(user.name || 'U')[0].toUpperCase()}
                </div>
                <span className="hidden xl:block max-w-[80px] truncate font-semibold">{user.name}</span>
                <span
                  className="hidden 2xl:block shrink-0 rounded-full px-1.5 py-0.5 text-[9px] font-black uppercase tracking-wider"
                  style={{
                    background: user.role === 'manager' ? 'var(--role-violet-bg)' : 'var(--role-cyan-bg)',
                    color: user.role === 'manager' ? 'var(--role-violet-text)' : 'var(--role-cyan-text)',
                  }}
                >
                  {user.role}
                </span>
                <ChevronDown className="h-3 w-3 shrink-0 opacity-40" />
              </button>

              {showUserMenu && (
                <>
                  <div className="fixed inset-0 z-40" onClick={() => setShowUserMenu(false)} />
                  <div
                    className="absolute right-0 mt-2 w-52 rounded-xl p-2 z-50"
                    style={{
                      background: 'var(--menu-bg)',
                      border: '1px solid var(--menu-border)',
                      boxShadow: 'var(--menu-shadow)',
                      backdropFilter: 'blur(20px)',
                    }}
                  >
                    <div className="px-3 py-1.5 text-[10px] font-bold uppercase tracking-widest" style={{ color: 'var(--text-muted)' }}>
                      Account
                    </div>
                    <div className="px-3 py-1.5 flex items-center gap-2">
                      <User className="h-3.5 w-3.5 shrink-0" style={{ color: 'var(--icon-accent)' }} />
                      <span className="text-xs break-all" style={{ color: 'var(--text-secondary)' }}>{user.email}</span>
                    </div>
                    <div className="my-1" style={{ height: 1, background: 'var(--border-subtle)' }} />
                    <button
                      onClick={logout}
                      className="w-full text-left rounded-full px-3 py-2 text-xs flex items-center gap-2 transition-colors"
                      style={{ color: 'var(--danger-text)' }}
                      onMouseEnter={e => (e.currentTarget.style.background = 'color-mix(in srgb, var(--danger-text) 10%, transparent)')}
                      onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}
                    >
                      <LogOut className="h-3.5 w-3.5" />
                      Sign out
                    </button>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
