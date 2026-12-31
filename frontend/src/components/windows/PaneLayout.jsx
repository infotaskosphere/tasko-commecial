// A page inside a window of its own: only the page. The header, menu, notices and search belong to the app around it.
import React, { useEffect, useLayoutEffect, useRef } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '@/contexts/AuthContext.jsx';
import GifLoader from '@/components/ui/GifLoader.jsx';
import { watchBanner } from '@/lib/bannerStandard';
import { forgetTyping, tellWhere } from '@/lib/windows/pane';
import '@/tasks-action-bar.css';
import './windows.css';

export default function PaneLayout({ children }) {
  const { user, loading } = useAuth();
  const location = useLocation(); const navigate = useNavigate();
  const main = useRef(null); const path = useRef(location.pathname); path.current = location.pathname;
  useLayoutEffect(() => watchBanner(main.current, () => path.current), [location.pathname, loading]);
  useEffect(() => { main.current?.scrollTo({ top: 0 }); forgetTyping(); }, [location.pathname]);
  useEffect(() => { tellWhere(location.pathname + location.search + location.hash); }, [location]);
  useEffect(() => { if (window.__onxPane) window.__onxPane.go = (to) => navigate(to); }, [navigate]);
  useEffect(() => {                                             // light or dark is chosen in the app around it
    const look = () => document.documentElement.classList.toggle('dark', localStorage.getItem('theme') === 'dark');
    const heard = (e) => { if (e.key === 'theme') look(); };
    look(); window.addEventListener('storage', heard);
    return () => window.removeEventListener('storage', heard);
  }, []);
  if (loading) return <GifLoader />;
  if (!user) return <Navigate to="/login" replace />;
  return (
    <div className="min-h-screen relative bg-[#F4F6FA] dark:bg-[#0f172a]">
      <main ref={main} style={{ padding: 'clamp(0.6rem, 1.4vw, 1.25rem)', position: 'relative', height: '100vh', overflowY: 'auto', overflowX: 'auto' }}>
        <div className="mx-auto w-full min-w-0" style={{ maxWidth: 'var(--content-max, 1400px)' }}><div className="w-full min-w-0">{children}</div></div>
      </main>
    </div>
  );
}
