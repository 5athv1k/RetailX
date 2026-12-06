'use client';

import { ReactNode, useEffect, useState } from 'react';
import { usePathname, useRouter } from 'next/navigation';

export default function RequireAuth({ children, role }: { children: ReactNode; role?: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const [status, setStatus] = useState<'checking' | 'ok' | 'denied'>('checking');

  useEffect(() => {
    try {
      const token = localStorage.getItem('retailiq_token');
      const raw = localStorage.getItem('retailiq_user');
      if (!token) {
        router.replace(`/login?next=${encodeURIComponent(pathname || '/')}`);
        return;
      }
      const user = JSON.parse(raw || '{}');
      if (role && user.role !== role) {
        setStatus('denied');
        return;
      }
      setStatus('ok');
    } catch {
      localStorage.removeItem('retailiq_token');
      localStorage.removeItem('retailiq_user');
      router.replace('/login');
    }
  }, [router, role, pathname]);

  if (status === 'checking') {
    return <div className="py-20 text-center text-slate-500">Checking access…</div>;
  }
  if (status === 'denied') {
    return <div className="py-20 text-center text-slate-500">You do not have access to this page.</div>;
  }
  return <>{children}</>;
}
