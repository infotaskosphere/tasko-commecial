import { useEffect, useRef } from 'react';
import { READ_CACHE_REFRESHED_EVENT } from '@/lib/api';

/**
 * Lists are shown at once from what this browser last loaded and refreshed in the background
 * (see readCache.js). When the background copy differs, re-run the page's loader so the screen
 * catches up. `prefixes`: API paths the page shows, e.g. ['/invoices'].
 */
export default function useReadCacheRefresh(prefixes, reload) {
  const reloadRef = useRef(reload);
  reloadRef.current = reload;
  const key = prefixes.join('|');
  useEffect(() => {
    let timer = null;
    const onRefresh = (e) => {
      const path = e?.detail?.path || '';
      if (!key.split('|').some((p) => path === p || path.startsWith(`${p}/`) || path.startsWith(p))) return;
      clearTimeout(timer);                         // several lists refreshed together -> one reload
      timer = setTimeout(() => { try { reloadRef.current?.(); } catch { /* ignore */ } }, 150);
    };
    window.addEventListener(READ_CACHE_REFRESHED_EVENT, onRefresh);
    return () => { clearTimeout(timer); window.removeEventListener(READ_CACHE_REFRESHED_EVENT, onRefresh); };
  }, [key]);
}
