import { createClient } from '@supabase/supabase-js';

export const supabaseUrl = import.meta.env.VITE_SUPABASE_URL || '';
export const supabaseAnonKey = import.meta.env.VITE_SUPABASE_ANON_KEY || import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY || '';
export const defaultAdminEmail = import.meta.env.VITE_DEFAULT_ADMIN_EMAIL || 'admin@market-pulse.local';
export const defaultAdminPassword = import.meta.env.VITE_DEFAULT_ADMIN_PASSWORD || 'MarketPulse@2026!';

export const hasSupabaseConfig = Boolean(supabaseUrl && supabaseAnonKey);

export const supabase = hasSupabaseConfig ? createClient(supabaseUrl, supabaseAnonKey) : null;

export async function refreshAccessToken() {
  if (!supabase) throw new Error('Supabase 未配置');
  const { data, error } = await supabase.auth.refreshSession();
  if (error) throw error;
  const token = data.session?.access_token;
  if (!token) throw new Error('登录会话已失效，请重新登录');
  return token;
}
