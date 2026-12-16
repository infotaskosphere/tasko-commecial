// Databridge: what the whole page shares (chosen client and year, the ledger names, the client's saved settings).
import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { dbApi } from './api';

const Ctx = createContext(null);
export const useDb = () => useContext(Ctx);

export function DbProvider({ ctx, clientId, fy, children }) {
  const [ledgers, setLedgers] = useState([]);
  const [groups, setGroups] = useState([]);
  const [settings, setSettings] = useState(null);

  const reloadLedgers = useCallback(async () => {
    if (!clientId) { setLedgers([]); return; }
    try {
      const r = await dbApi.ledgers(clientId, '');
      setLedgers(r.ledgers || []);
      setGroups(r.groups || []);
    } catch { /* the drop-downs still accept typed names */ }
  }, [clientId]);

  const reloadSettings = useCallback(async () => {
    if (!clientId) { setSettings(null); return; }
    try { setSettings(await dbApi.settings(clientId)); } catch { setSettings(null); }
  }, [clientId]);

  useEffect(() => { reloadLedgers(); reloadSettings(); }, [reloadLedgers, reloadSettings]);

  const client = useMemo(() => [...(ctx?.clients || []), ...(ctx?.other_clients || [])].find((c) => c.id === clientId) || null, [ctx, clientId]);
  const value = useMemo(
    () => ({ ctx, clientId, client, fy, ledgers, groups, settings, setSettings, reloadLedgers, reloadSettings }),
    [ctx, clientId, client, fy, ledgers, groups, settings, reloadLedgers, reloadSettings],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
