import { request } from './client'

export interface Category {
  id: string
  platform: string
  path: string
  required_fields: string[]
}

export interface ProductSummary {
  id: string
  title: string
  status: string
  status_label: string
  origin: string | null
  category: { id: string; path: string } | null
  completeness: number | null
  completeness_label: string
  readiness: string
  readiness_label: string
  needs_attention: boolean
  missing: string[] | null
  updated_at: string
}

export interface ProductDetail extends ProductSummary {
  evidence: Record<string, EvidenceItem[]>
  assets: Array<Record<string, unknown>>
  variants: Array<Record<string, unknown>>
  gaps: Array<{ field_key: string | null; reason: string }>
  category_required_fields: string[]
}

export interface EvidenceItem {
  source_type: string
  confidence: string | null
  value_path: string | null
  value_raw: string | null
  collected_at: string
  is_missing: boolean
}

export interface ProductList {
  items: ProductSummary[]
  total: number
  page: number
  page_size: number
}

export function listCategories(): Promise<{ items: Category[] }> {
  return request('/api/v1/sourcing/categories')
}

export function listProducts(
  tab: string,
  page: number,
  pageSize = 20,
  keyword = '',
): Promise<ProductList> {
  const q = keyword === '' ? '' : `&q=${encodeURIComponent(keyword)}`
  return request(`/api/v1/products?tab=${tab}&page=${page}&page_size=${pageSize}${q}`)
}

export function getProduct(id: string): Promise<ProductDetail> {
  return request(`/api/v1/products/${id}`)
}

export function searchOffers(keyword: string): Promise<{
  items: Array<Record<string, unknown>>
  message: string | null
}> {
  return request(`/api/v1/sourcing/offers/search?keyword=${encodeURIComponent(keyword)}`)
}

export interface ProductCreateBody {
  title: string
  category_id?: string | null
  origin?: string | null
  status?: string
  fields?: Record<string, string>
}

export function createProduct(body: ProductCreateBody): Promise<ProductDetail> {
  return request('/api/v1/products', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function changeProductStatus(
  id: string,
  status: string,
): Promise<{ id: string; status: string; status_label: string }> {
  return request(`/api/v1/products/${id}/status`, {
    method: 'PATCH',
    body: JSON.stringify({ status }),
  })
}

export function addOffers(items: Array<Record<string, unknown>>): Promise<{
  added: number
  updated: number
  rejected: number
  items: Array<{ ok: boolean; reasons?: string[] }>
}> {
  return request('/api/v1/sourcing/offers', {
    method: 'POST',
    body: JSON.stringify({ items }),
  })
}
