'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { api } from '../../lib/api';
import { Zap, Mail, Lock, ArrowRight, Eye, EyeOff } from 'lucide-react';

const showDemoAccounts = process.env.NEXT_PUBLIC_RETAILX_DEMO !== 'false';

export default function Login() {
  const [email, setEmail] = useState(showDemoAccounts ? 'analyst@retail.ai' : '');
  const [password, setPassword] = useState(showDemoAccounts ? 'analyst123' : '');
  const [err, setErr] = useState('');
  const [loading, setLoading] = useState(false);
  const [showPw, setShowPw] = useState(false);
  const router = useRouter();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr('');
    setLoading(true);
    try {
      const d = await api('/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) });
      localStorage.setItem('retailiq_token', d.access_token);
      localStorage.setItem('retailiq_user', JSON.stringify(d.user));
      router.push('/');
    } catch {
      setErr('Invalid credentials. Please try again.');
    } finally {
      setLoading(false);
    }
  }

  const DEMO_ACCOUNTS = [
    { label: 'Analyst', email: 'analyst@retail.ai', password: 'analyst123' },
    { label: 'Manager', email: 'manager@retail.ai', password: 'manager123' },
  ];

  return (
    <div className="sign-in-shell">
      <div className="w-full max-w-md animate-slide-up">
        <div className="mb-7 flex flex-col items-center text-center">
          <div className="brand-mark mb-4 flex h-12 w-12 items-center justify-center">
            <Zap className="h-6 w-6" aria-hidden="true" />
          </div>
          <h1 className="section-title">Sign in to RetailX</h1>
        </div>

        <div className="card-premium p-7 sm:p-9">
          <form onSubmit={submit} className="space-y-4">
            {/* Email */}
            <div className="relative">
              <Mail className="absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 pointer-events-none" style={{ color: 'var(--text-muted)' }} />
              <input
                type="email"
                className="input-dark pl-10"
                value={email}
                onChange={e => setEmail(e.target.value)}
                placeholder="Email address"
                aria-label="Email address"
                name="email"
                autoComplete="email"
                required
              />
            </div>

            {/* Password */}
            <div className="relative">
              <Lock className="absolute left-3.5 top-1/2 -translate-y-1/2 h-4 w-4 pointer-events-none" style={{ color: 'var(--text-muted)' }} />
              <input
                type={showPw ? 'text' : 'password'}
                className="input-dark pl-10 pr-10"
                value={password}
                onChange={e => setPassword(e.target.value)}
                placeholder="Password"
                aria-label="Password"
                name="password"
                autoComplete="current-password"
                required
              />
              <button
                type="button"
                onClick={() => setShowPw(!showPw)}
                aria-label={showPw ? 'Hide password' : 'Show password'}
                aria-pressed={showPw}
                className="absolute right-3.5 top-1/2 -translate-y-1/2 transition-opacity hover:opacity-80"
                style={{ color: 'var(--text-muted)' }}
              >
                {showPw ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>

            {err && (
              <div
                className="rounded-xl px-4 py-3 text-sm flex items-center gap-2"
                role="alert"
                style={{ background: 'var(--pill-bg)', color: 'var(--danger-text)' }}
              >
                <span className="text-[var(--danger-text)]">⚠</span> {err}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="btn-brand w-full justify-center py-3 text-sm"
              style={{ opacity: loading ? 0.7 : 1 }}
            >
              {loading ? (
                <span className="flex items-center gap-2">
                  <span className="h-4 w-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  Signing in…
                </span>
              ) : (
                <span className="flex items-center gap-2">
                  Sign in <ArrowRight className="h-4 w-4" />
                </span>
              )}
            </button>
          </form>

          {showDemoAccounts && <div className="mt-6">
            <div
              className="text-[10px] font-bold uppercase tracking-widest mb-3 text-center"
              style={{ color: 'var(--text-muted)' }}
            >
              Demo accounts
            </div>
            <div className="grid grid-cols-2 gap-2">
              {DEMO_ACCOUNTS.map(acc => (
                <button
                  key={acc.label}
                  type="button"
                  onClick={() => { setEmail(acc.email); setPassword(acc.password); }}
                  className="demo-account min-w-0 p-3 text-left"

                >
                  <div className="text-xs font-bold">{acc.label}</div>
                  <div className="text-[10px] mt-0.5 opacity-70 truncate">{acc.email}</div>
                </button>
              ))}
            </div>
          </div>}
        </div>
      </div>
    </div>
  );
}
