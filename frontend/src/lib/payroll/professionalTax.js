// professionalTax.js — professional tax by state, ready filled for financial year 2026-27.
//
// Checked on 1 January 2027 against two published state-wise lists. The state can change a rate at any time, so every
// amount stays editable in Payroll → Settings.
//
// basis 'month': the slab is found from that month's salary and the amount is taken that month
//       'year' : the slab is found from a year's salary; a twelfth is taken each month and the balance in March
//       'half' : the slab is found from six months' salary; the whole amount is taken in `halfMonths`
// `upto: null` means "and above". `women` = salary up to which women pay nothing.

const m = (upto, amount, februaryAmount) => (februaryAmount == null ? { upto, amount } : { upto, amount, februaryAmount });

export const PT_STATES = [
  { code: 'AP', gst: ['37', '28'], name: 'Andhra Pradesh', basis: 'month', slabs: [m(15000, 0), m(20000, 150), m(null, 200)] },
  { code: 'AS', gst: ['18'], name: 'Assam', basis: 'month', slabs: [m(15000, 0), m(24999.99, 180), m(null, 208)] },
  { code: 'BR', gst: ['10'], name: 'Bihar', basis: 'year', slabs: [m(300000, 0), m(500000, 1000), m(1000000, 2000), m(null, 2500)] },
  { code: 'GJ', gst: ['24'], name: 'Gujarat', basis: 'month', slabs: [m(12000, 0), m(null, 200)] },
  { code: 'JH', gst: ['20'], name: 'Jharkhand', basis: 'year', slabs: [m(300000, 0), m(500000, 1200), m(800000, 1800), m(1000000, 2100), m(null, 2500)] },
  { code: 'KA', gst: ['29'], name: 'Karnataka', basis: 'month', slabs: [m(24999.99, 0), m(null, 200, 300)] },
  { code: 'KL', gst: ['32'], name: 'Kerala', basis: 'half', halfMonths: [8, 2], slabs: [m(11999.99, 0), m(17999.99, 320), m(29999.99, 450), m(44999.99, 600), m(99999.99, 750), m(124999.99, 1000), m(null, 1250)] },
  { code: 'MP', gst: ['23'], name: 'Madhya Pradesh', basis: 'year', slabs: [m(225000, 0), m(300000, 1500), m(400000, 2000), m(null, 2500)] },
  { code: 'MH', gst: ['27'], name: 'Maharashtra', basis: 'month', women: 25000, slabs: [m(7500, 0), m(10000, 175), m(null, 200, 300)] },
  { code: 'MN', gst: ['14'], name: 'Manipur', basis: 'year', slabs: [m(100000, 0), m(200000, 1800), m(null, 2500)], check: true },
  { code: 'ML', gst: ['17'], name: 'Meghalaya', basis: 'month', slabs: [m(null, 0)], own: true },
  { code: 'MZ', gst: ['15'], name: 'Mizoram', basis: 'month', slabs: [m(5000, 0), m(8000, 75), m(10000, 120), m(12000, 150), m(15000, 180), m(20000, 195), m(null, 208)] },
  { code: 'NL', gst: ['13'], name: 'Nagaland', basis: 'month', slabs: [m(3999.99, 0), m(4999.99, 35), m(6999.99, 75), m(8999.99, 110), m(11999.99, 180), m(null, 208)] },
  { code: 'PY', gst: ['34'], name: 'Puducherry', basis: 'half', halfMonths: [9, 3], slabs: [m(null, 0)], own: true },
  { code: 'PB', gst: ['03'], name: 'Punjab', basis: 'month', slabs: [m(null, 0)], own: true },
  { code: 'SK', gst: ['11'], name: 'Sikkim', basis: 'month', slabs: [m(20000, 0), m(30000, 125), m(40000, 150), m(null, 200)] },
  { code: 'TN', gst: ['33'], name: 'Tamil Nadu (Chennai rates)', basis: 'half', halfMonths: [9, 3], slabs: [m(21000, 0), m(30000, 180), m(45000, 425), m(60000, 930), m(75000, 1025), m(null, 1250)], check: true },
  { code: 'TS', gst: ['36'], name: 'Telangana', basis: 'month', slabs: [m(15000, 0), m(20000, 150), m(null, 200)] },
  { code: 'TR', gst: ['16'], name: 'Tripura', basis: 'month', slabs: [m(7500, 0), m(15000, 150), m(null, 208)] },
  { code: 'WB', gst: ['19'], name: 'West Bengal', basis: 'month', slabs: [m(20000, 0), m(30000, 100), m(50000, 140), m(100000, 170), m(null, 208)] },
  // No professional tax on salaries
  ...[['AN', '35', 'Andaman and Nicobar Islands'], ['AR', '12', 'Arunachal Pradesh'], ['CH', '04', 'Chandigarh'], ['CG', '22', 'Chhattisgarh'],
    ['DN', '26', 'Dadra and Nagar Haveli and Daman and Diu'], ['DL', '07', 'Delhi'], ['GA', '30', 'Goa'], ['HR', '06', 'Haryana'],
    ['HP', '02', 'Himachal Pradesh'], ['JK', '01', 'Jammu and Kashmir'], ['LA', '38', 'Ladakh'], ['LD', '31', 'Lakshadweep'],
    ['OD', '21', 'Odisha'], ['RJ', '08', 'Rajasthan'], ['UP', '09', 'Uttar Pradesh'], ['UK', '05', 'Uttarakhand'],
  ].map(([code, gst, name]) => ({ code, gst: [gst], name, basis: 'month', slabs: [], none: true })),
].sort((a, b) => a.name.localeCompare(b.name));

export const ptState = (code) => PT_STATES.find((s) => s.code === code) || null;

/** The state for a company: from its GST number's first two digits, else the state's name. */
export function stateFromCompany(hint) {
  const gst = String(hint?.code || '').padStart(2, '0');
  const name = String(hint?.name || '').trim().toLowerCase();
  const found = (hint?.code && PT_STATES.find((s) => s.gst.includes(gst)))
    || (name && PT_STATES.find((s) => s.name.toLowerCase() === name || s.name.toLowerCase().startsWith(`${name} (`)));
  return found ? found.code : '';
}

/** Settings → professional tax, filled with the state's own amounts. */
export function ptForState(code, pt = {}) {
  const s = ptState(code);
  return {
    enabled: pt.enabled !== false,
    state: s ? s.code : '',
    basis: s?.basis || 'month',
    halfMonths: s?.halfMonths || [9, 3],
    women: s?.women || 0,
    slabs: (s?.slabs || []).map((x) => ({ ...x })),
  };
}

const OLD_DEFAULT = '[[7500,0,null],[10000,175,null],[null,200,300]]';
const shape = (slabs) => JSON.stringify((slabs || []).map((x) => [Number.isFinite(x.upto) ? x.upto : null, x.amount, x.februaryAmount ?? null]));

/** Before this list existed every firm started with Maharashtra's slabs. Left untouched, they were never a choice. */
export const isOldDefault = (pt) => pt?.state === 'MH' && !pt.basis && shape(pt.slabs) === OLD_DEFAULT;

/** Professional tax of one person for one month. `gross` is that month's pay, `full` the full monthly salary. */
export function professionalTax(pt, { gross, full, month, gender }) {
  if (!pt?.enabled || !(gross > 0) || !pt.slabs?.length) return 0;
  const basis = pt.basis || 'month';
  const monthly = full > 0 ? full : gross;
  const base = basis === 'year' ? monthly * 12 : basis === 'half' ? monthly * 6 : gross;
  if (gender === 'F' && Number(pt.women) > 0 && gross <= Number(pt.women)) return 0;
  const open = (x) => x.upto == null || x.upto === '' || !Number.isFinite(Number(x.upto));
  const rows = [...pt.slabs].sort((a, b) => (open(a) ? 1 : 0) - (open(b) ? 1 : 0) || Number(a.upto) - Number(b.upto));
  const slab = rows.find((x) => open(x) || base <= Number(x.upto)) || rows[rows.length - 1];
  const amount = Number(slab.amount) || 0;
  if (basis === 'half') return (pt.halfMonths || [9, 3]).includes(month) ? amount : 0;
  if (basis === 'year') {
    const part = Math.floor(amount / 12);
    return month === 3 ? amount - part * 11 : part;
  }
  return month === 2 && slab.februaryAmount != null && slab.februaryAmount !== '' ? Number(slab.februaryAmount) : amount;
}
