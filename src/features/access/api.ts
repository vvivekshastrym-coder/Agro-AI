/**
 * Shared typed App-Only Feature Access & Waitlist client (Website + Capacitor App).
 */
import { z } from 'zod';

export const FeatureAccessSchema = z.object({
  feature_key: z.string(),
  allowed: z.boolean(),
  mode: z.enum(['full', 'preview_app_required', 'disabled']),
  reason: z.string().nullable().optional(),
  coming_soon: z.boolean(),
  play_store_url: z.string().nullable().optional(),
  android_package_id: z.string().nullable().optional(),
});

export type FeatureAccess = z.infer<typeof FeatureAccessSchema>;

export async function fetchFeatureAccessMatrix(
  clientPlatform: 'web' | 'android' | 'ios' = 'web',
  baseUrl = '',
): Promise<Record<string, FeatureAccess>> {
  const res = await fetch(`${baseUrl}/api/access/features?client_platform=${clientPlatform}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = await res.json();
  return z.record(z.string(), FeatureAccessSchema).parse(data.features || {});
}

export async function joinLaunchWaitlist(
  payload: { feature_key: string; email?: string; phone?: string },
  baseUrl = '',
): Promise<{ id: string; status: string; message: string }> {
  const res = await fetch(`${baseUrl}/api/access/waitlist`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}
