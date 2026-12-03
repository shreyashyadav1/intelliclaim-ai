import axios from 'axios';
import { setFlagThreshold } from '../utils/format';
import { API_KEY_HEADER, forgetApiKey, getApiKey, requestApiKey } from './apiKey';

/**
 * Base URL of the IntelliClaim API, including the `/api` prefix,
 * e.g. `http://localhost:8000/api` (see .env.example).
 */
export const API_BASE_URL = (import.meta.env.VITE_API_URL || 'http://localhost:8000/api').replace(/\/+$/, '');

// OCR, LLM extraction and validation routinely take longer than a CRUD call.
const SLOW_REQUEST = { timeout: 120_000 };
const BULK_REQUEST = { timeout: 300_000 };

const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30_000,
});

// The `code` of a 401 the backend sends when its API_KEYS setting needs a key.
const API_KEY_MESSAGES = {
  api_key_missing: 'This change needs an API key.',
  api_key_invalid: 'The server did not accept the API key.',
};

/**
 * Error returned by every API call. `message` is always safe to show to users;
 * `code` is the backend's machine-readable reason, when it sends one.
 */
export class ApiError extends Error {
  constructor(message, { status = null, detail = null, code = null, cause } = {}) {
    super(message, { cause });
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.code = code;
  }

  /** True when the server refused the request for want of a valid API key. */
  get needsApiKey() {
    return this.status === 401 && Object.hasOwn(API_KEY_MESSAGES, this.code ?? '');
  }
}

const FALLBACK_MESSAGES = {
  400: 'The server rejected the request.',
  401: 'This action requires an admin key and is disabled on the public demo.',
  404: 'The requested item no longer exists.',
  413: 'The file is too large. The maximum size is 50 MB.',
  415: 'This file type is not supported.',
  422: 'Some of the submitted data is invalid.',
  429: 'Too many requests. Please wait a moment and try again.',
  500: 'The server hit an unexpected error. Please try again.',
  502: 'The AI provider failed to respond. Please try again.',
  503: 'The AI provider is not configured on the server.',
};

// FastAPI returns {"detail": "..."}; request-validation errors carry a list of {msg}.
function readDetail(data) {
  const detail = data?.detail;
  if (typeof detail === 'string') return detail.trim() || null;
  if (Array.isArray(detail)) {
    const messages = detail.map((item) => item?.msg).filter(Boolean);
    return messages.length > 0 ? messages.join('; ') : null;
  }
  return null;
}

// The failed request's config travels with the error (as its cause), so the key is
// blanked out of it before anything could log or display it.
function redactApiKey(config) {
  const headers = config?.headers;
  if (typeof headers?.has === 'function' && headers.has(API_KEY_HEADER)) headers.set(API_KEY_HEADER, '[redacted]');
}

function toApiError(error) {
  if (error instanceof ApiError) return error;
  if (!axios.isAxiosError(error)) {
    return new ApiError(error?.message || 'Something went wrong.', { cause: error });
  }
  redactApiKey(error.config);

  const { response } = error;
  if (!response) {
    const timedOut = error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT';
    const message = timedOut
      ? 'The server took too long to respond. Please try again.'
      : `Cannot reach the IntelliClaim API at ${API_BASE_URL}. Check that the backend is running.`;
    return new ApiError(message, { cause: error });
  }

  const { status } = response;
  const detail = readDetail(response.data);
  const code = typeof response.data?.code === 'string' ? response.data.code : null;
  // A 401 detail is written for API clients (which header to send); the UI has its own
  // wording for a missing API key, and for the admin key the public demo does not share.
  const message = (status === 401 && API_KEY_MESSAGES[code])
    || (status !== 401 && detail)
    || FALLBACK_MESSAGES[status]
    || `Request failed with HTTP ${status}.`;
  return new ApiError(message, { status, detail, code, cause: error });
}

// Requests that only read never need the key, so it is not sent with them: fewer
// copies of it in flight, and no CORS preflight for every GET.
const READ_METHODS = new Set(['get', 'head', 'options']);

// Sends the saved API key, if there is one, with every request that can change data.
api.interceptors.request.use((config) => {
  const key = getApiKey();
  if (key && !READ_METHODS.has(config.method?.toLowerCase())) config.headers.set(API_KEY_HEADER, key);
  return config;
});

function apiKeyRefusal(error) {
  const { response } = error ?? {};
  return response?.status === 401 && Object.hasOwn(API_KEY_MESSAGES, response.data?.code ?? '');
}

/**
 * A request the server refused for want of a valid API key waits while the user is
 * asked for one, then goes again with it (the refusal came before the server did
 * anything). If the user cancels, it fails with the usual error.
 */
async function retryWithApiKey(error) {
  const { config } = error;
  const sentKey = config.headers?.get?.(API_KEY_HEADER) ?? null;
  const savedKey = getApiKey();
  if (!savedKey || savedKey === sentKey) {
    if (sentKey) forgetApiKey();
    if (!(await requestApiKey({ rejected: Boolean(sentKey) }))) throw toApiError(error);
  }
  // Otherwise a key was saved while this request was in flight: just send it.
  return api.request(config);
}

api.interceptors.response.use(
  (response) => response.data,
  (error) => (apiKeyRefusal(error) && error.config ? retryWithApiKey(error) : Promise.reject(toApiError(error))),
);

/**
 * User-facing message for a failed call. `overrides` maps HTTP status codes to
 * context-specific wording, e.g. `{ 401: 'Deleting is disabled on the public demo.' }`.
 * A missing or refused API key keeps its own message, whatever the overrides say.
 */
export function getErrorMessage(error, overrides = {}) {
  const apiError = toApiError(error);
  if (apiError.needsApiKey) return apiError.message;
  return overrides[apiError.status] ?? apiError.message;
}

/* ── Documents ── */
export const documentsApi = {
  upload: (file, onUploadProgress) => {
    const formData = new FormData();
    formData.append('file', file);
    return api.post('/documents/upload', formData, { ...SLOW_REQUEST, onUploadProgress });
  },
  list: (params) => api.get('/documents', { params }),
  get: (id) => api.get(`/documents/${id}`),
  delete: (id) => api.delete(`/documents/${id}`),
};

/* ── Claims ── */
export const claimsApi = {
  list: (params) => api.get('/claims', { params }),
  get: (id) => api.get(`/claims/${id}`),
  update: (id, data) => api.put(`/claims/${id}`, data),
  delete: (id) => api.delete(`/claims/${id}`),
  getDocuments: (id) => api.get(`/claims/${id}/documents`),
};

/* ── Extraction ── */
export const extractionApi = {
  extract: (documentId) => api.post(`/extract/${documentId}`, null, SLOW_REQUEST),
  getResults: (documentId) => api.get(`/extract/${documentId}/results`),
};

/* ── RAG ── */
export const ragApi = {
  query: (question, topK = 5) => api.post('/rag/query', { question, top_k: topK }, SLOW_REQUEST),
  indexDocument: (documentId) => api.post(`/rag/index/${documentId}`, null, SLOW_REQUEST),
  indexAll: () => api.post('/rag/index-all', null, BULK_REQUEST),
  getStats: () => api.get('/rag/stats'),
};

/* ── Analytics ── */
export const analyticsApi = {
  getOverview: () => api.get('/analytics/overview'),
  getClaimsTrend: (days = 30) => api.get('/analytics/claims-trend', { params: { days } }),
  getRiskDistribution: () => api.get('/analytics/risk-distribution'),
  getRecentClaims: (limit = 10) => api.get('/analytics/recent-claims', { params: { limit } }),
};

/* ── Validation ── */

/** Maximum number of claim IDs POST /batch-validate accepts per request. */
export const BATCH_VALIDATE_LIMIT = 100;

export const validationApi = {
  validate: (claimId) => api.post(`/validate/${claimId}`, null, SLOW_REQUEST),
  /** Flagged claims. The response's flag_threshold also sets the risk bands used for colours. */
  getFlagged: async (params) => {
    const data = await api.get('/validate/flagged', { params });
    setFlagThreshold(data?.flag_threshold);
    return data;
  },
  /**
   * Validates claims through POST /batch-validate, sending sequential requests of at
   * most BATCH_VALIDATE_LIMIT IDs. Resolves to `{ results, total_validated }`.
   */
  batchValidate: async (claimIds) => {
    const results = [];
    for (let start = 0; start < claimIds.length; start += BATCH_VALIDATE_LIMIT) {
      const chunk = claimIds.slice(start, start + BATCH_VALIDATE_LIMIT);
      const response = await api.post('/batch-validate', { claim_ids: chunk }, BULK_REQUEST);
      results.push(...(response.results ?? []));
    }
    return { results, total_validated: results.length };
  },
};

export default api;
