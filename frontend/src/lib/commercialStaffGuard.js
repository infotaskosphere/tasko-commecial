import api from './api';
import { isPlatformOwner } from './commercialPermissionMatrix';

// Existing Users UI still posts to /auth/register. Only licensed company
// admins are routed through the commercial onboarding endpoint. Internal
// platform owners continue using the existing user-creation process.

const readStoredUser = () => {
  try {
    const raw = localStorage.getItem('user') || sessionStorage.getItem('user');
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
};

api.interceptors.request.use((config) => {
  const path = String(config.url || '').split('?')[0].replace(/\/+$/, '');
  if (config.method?.toLowerCase() !== 'post' || path !== '/auth/register') return config;

  const user = readStoredUser();
  if (isPlatformOwner(user)) return config;
  if (String(user?.role || '').toLowerCase() !== 'admin') return config;

  // A commercial administrator has a company/license context. Do not alter
  // the existing /auth/register workflow for system/internal administrators.
  if (!user?.company_id) return config;

  const payload = typeof config.data === 'string' ? (() => {
    try { return JSON.parse(config.data); } catch { return {}; }
  })() : (config.data || {});

  const role = String(payload.role || 'staff').toLowerCase();
  if (!['staff', 'manager'].includes(role)) return config;

  config.url = '/commercial-onboarding/create-staff';
  // Every field of the Add Member form goes through; the server works out which of the licensee's
  // companies the member belongs to (the one picked, otherwise the administrator's own).
  config.data = {
    full_name: payload.full_name,
    email: payload.email,
    password: payload.password,
    role,
    company_name: payload.company_name || '',
    company_id: payload.company_id || '',
    departments: payload.departments || [],
    phone: payload.phone || null,
    birthday: payload.birthday || null,
    telegram_id: payload.telegram_id ?? null,
    punch_in_time: payload.punch_in_time || null,
    grace_time: payload.grace_time || null,
    punch_out_time: payload.punch_out_time || null,
    joining_date: payload.joining_date || null,
    training_period_end: payload.training_period_end || null,
    payroll_date: payload.payroll_date || null,
    monthly_salary: payload.monthly_salary ?? null,
    profile_picture: payload.profile_picture || null,
  };
  return config;
});
