// Databridge: talking to Tally through the OneNexa software on this computer (dsc-agent/modules/tally.js).
import { agentWeb, getAgentHealth, localAccessBlocked } from '@/lib/desktopAgent';

const KEY = 'databridge:tally-at';
export function getWhere() {
  try { const w = JSON.parse(localStorage.getItem(KEY) || '{}'); return { host: w.host || '127.0.0.1', port: Number(w.port) || 9000 }; } catch { return { host: '127.0.0.1', port: 9000 }; }
}
export function setWhere(w) { try { localStorage.setItem(KEY, JSON.stringify(w)); } catch { /* the default is used */ } }

/** { state: 'blocked' | 'noapp' | 'old' | 'closed' | 'open', companies, message } */
export async function lookForTally() {
  const health = await getAgentHealth(5000);
  if (!health) return { state: (await localAccessBlocked()) ? 'blocked' : 'noapp', companies: [] };
  if (!(health.features || []).includes('tally')) return { state: 'old', companies: [] };
  try {
    const r = await agentWeb('/web/tally/status', getWhere(), 20000);
    return { state: r.running ? 'open' : 'closed', companies: r.companies || [], message: r.message || '' };
  } catch (e) { return { state: 'closed', companies: [], message: e.message }; }
}

export const readNames = (company) => agentWeb('/web/tally/names', { company, ...getWhere() }, 400000).then((r) => r.xml);
export const sendLot = (job) => agentWeb('/web/tally/send', { ...job, ...getWhere() }, 1500000);
