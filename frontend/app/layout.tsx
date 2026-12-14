'use client';

import './globals.css';
import Navbar from '../components/Navbar';
import { Suspense } from 'react';

// Runs before first paint: reads the saved theme (or defaults to light) so
// the page never flashes the wrong colors.
const THEME_INIT = `try{var t=localStorage.getItem('retailx-theme');if(t!=='light'&&t!=='dark'){t='light'}document.documentElement.setAttribute('data-theme',t)}catch(e){document.documentElement.setAttribute('data-theme','light')}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <title>RetailX · Demand Forecasting &amp; Dynamic Pricing</title>
        <meta name="description" content="AI-powered retail demand forecasting and constrained dynamic pricing optimization. XGBoost forecasting, elasticity modeling, and human-in-the-loop approvals." />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT }} />
      </head>
      <body className="min-h-screen antialiased" style={{ background: 'var(--bg-base)', color: 'var(--text-primary)' }}>
        <Navbar />
        <main className="relative z-10 mx-auto max-w-7xl px-4 sm:px-6 py-8">
          <Suspense fallback={<div>Loading…</div>}>{children}</Suspense>
        </main>
      </body>
    </html>
  );
}
