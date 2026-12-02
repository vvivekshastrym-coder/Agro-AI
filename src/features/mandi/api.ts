/**
 * Shared typed Mandi API client for Agro AI (Website + Capacitor Mobile App).
 * Single source of truth: reads only verified, non-test records from /api/markets/*.
 */
import { z } from 'zod';

export const MandiPriceRecordSchema = z.object({
  id: z.string(),
  market: z.string(),
  district: z.string(),
  state: z.string(),
  taluk: z.string().nullable().optional(),
  commodity: z.string(),
  variety: z.string().default(''),
  grade: z.string().default(''),
  min_price: z.number().positive(),
  max_price: z.number().positive(),
  modal_price: z.number().positive(),
  unit: z.string(),
  unit_normalised: z.string().default('Rs/quintal'),
  min_price_normalised: z.number().nullable().optional(),
  max_price_normalised: z.number().nullable().optional(),
  modal_price_normalised: z.number().nullable().optional(),
  reporting_date: z.string(),
  last_updated: z.string().nullable().optional(),
  source_name: z.string(),
  origin_label: z.enum(['Automatically fetched', 'Manually Updated']),
  source_label: z.string(),
  verification_status: z.literal('verified'),
  freshness: z.enum(['fresh', 'delayed', 'stale', 'unavailable']),
  stale_warning: z.boolean(),
});

export type MandiPriceRecord = z.infer<typeof MandiPriceRecordSchema>;

export const MandiEmptyFallbackSchema = z.object({
  last_reported_price: MandiPriceRecordSchema.nullable(),
  nearest_markets: z.array(MandiPriceRecordSchema),
});

export const MandiPricesResponseSchema = z.object({
  total: z.number(),
  page: z.number(),
  limit: z.number(),
  has_more: z.boolean(),
  records: z.array(MandiPriceRecordSchema),
  empty_fallback: MandiEmptyFallbackSchema.nullable().optional(),
  sources: z.array(z.string()).optional(),
  last_updated: z.string().optional(),
});

export type MandiPricesResponse = z.infer<typeof MandiPricesResponseSchema>;

export const MandiFiltersResponseSchema = z.object({
  states: z.array(z.string()),
  districts: z.array(z.string()),
  commodities: z.array(z.string()),
});

export type MandiFiltersResponse = z.infer<typeof MandiFiltersResponseSchema>;

export interface MandiQueryParams {
  commodity?: string;
  state?: string;
  district?: string;
  market?: string;
  market_date?: string;
  search?: string;
  page?: number;
  limit?: number;
}

export async function fetchFarmerMandiPrices(
  params: MandiQueryParams,
  baseUrl = '',
): Promise<MandiPricesResponse> {
  const qs = new URLSearchParams();
  if (params.commodity) qs.set('commodity', params.commodity);
  if (params.state) qs.set('state', params.state);
  if (params.district) qs.set('district', params.district);
  if (params.market) qs.set('market', params.market);
  if (params.market_date) qs.set('market_date', params.market_date);
  if (params.search) qs.set('search', params.search);
  qs.set('page', String(params.page ?? 1));
  qs.set('limit', String(Math.min(params.limit ?? 50, 50)));

  const res = await fetch(`${baseUrl}/api/markets/prices?${qs.toString()}`);
  if (!res.ok) {
    throw new Error(`Failed to fetch mandi prices (HTTP ${res.status})`);
  }
  const json = await res.json();
  return MandiPricesResponseSchema.parse(json);
}

export async function fetchFarmerMandiFilters(
  state?: string,
  baseUrl = '',
): Promise<MandiFiltersResponse> {
  const qs = new URLSearchParams();
  if (state) qs.set('state', state);
  const res = await fetch(`${baseUrl}/api/markets/filters?${qs.toString()}`);
  if (!res.ok) {
    throw new Error(`Failed to fetch mandi filters (HTTP ${res.status})`);
  }
  const json = await res.json();
  return MandiFiltersResponseSchema.parse(json);
}
