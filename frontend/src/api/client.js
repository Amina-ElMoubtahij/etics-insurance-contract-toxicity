const API_BASE_URL = (
  import.meta.env.VITE_API_URL
  || import.meta.env.VITE_API_BASE_URL
  || 'http://localhost:8000'
).replace(/\/$/, '');
const REQUEST_TIMEOUT_MS = 180000;

export class ApiError extends Error {
  constructor(message, status = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function readError(response) {
  try {
    const body = await response.json();
    return body.detail || body.message || `Erreur API (${response.status})`;
  } catch {
    return `Erreur API (${response.status})`;
  }
}

async function request(path, options = {}) {
  let response;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    response = await fetch(`${API_BASE_URL}${path}`, { ...options, signal: controller.signal });
  } catch (error) {
    if (error?.name === 'AbortError') {
      throw new ApiError(`L’API ETICS (${API_BASE_URL}) n’a pas répondu après ${REQUEST_TIMEOUT_MS / 1000} secondes.`);
    }
    const detail = error instanceof Error ? ` Détail navigateur : ${error.message}.` : '';
    throw new ApiError(`Impossible de joindre l’API ETICS (${API_BASE_URL}). Vérifiez que FastAPI est démarré et que CORS autorise cette origine.${detail}`);
  } finally {
    clearTimeout(timeout);
  }
  if (!response.ok) throw new ApiError(await readError(response), response.status);
  try {
    return await response.json();
  } catch {
    throw new ApiError('La réponse de l’API est vide ou ne contient pas un JSON valide.', response.status);
  }
}

export function getApiHealth() {
  return request('/health');
}

export function uploadCp(file) {
  const form = new FormData();
  form.append('file', file);
  return request('/api/v1/cp', { method: 'POST', body: form });
}

export function associateCg(cpId, cgId) {
  return request(`/api/v1/cp/${encodeURIComponent(cpId)}/cg`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cg_id: cgId }),
  });
}

export function uploadCgPdf(cpId, file, { reference_attendue = null, version_attendue = null } = {}) {
  const form = new FormData();
  form.append('file', file);
  if (reference_attendue) form.append('reference_attendue', reference_attendue);
  if (version_attendue) form.append('version_attendue', version_attendue);
  return request(`/api/v1/cp/${encodeURIComponent(cpId)}/cg`, {
    method: 'POST',
    body: form,
  });
}

export async function getReport(reportId) {
  const report = await request(`/api/v1/rapport/${encodeURIComponent(reportId)}`);
  const valid = report && Number.isFinite(report.score_moyen_clauses)
    && Number.isInteger(report.nb_clauses_totales)
    && Number.isInteger(report.nb_clauses_prioritaires)
    && typeof report.niveau_risque_global === 'string'
    && Array.isArray(report.top_clauses)
    && Array.isArray(report.limites);
  if (!valid) throw new ApiError('Le rapport retourné par l’API ne respecte pas le format attendu.');
  return report;
}

export function getReports(limit = 50) {
  return request(`/api/v1/rapports?limit=${encodeURIComponent(limit)}`);
}

export function getAnalytics({ assureur = null, produit = null } = {}) {
  const params = new URLSearchParams();
  if (assureur && assureur !== 'Tous') params.set('assureur', assureur);
  if (produit && produit !== 'Tous') params.set('produit', produit);
  const qs = params.toString();
  return request(`/api/v1/stats/analytics${qs ? `?${qs}` : ''}`);
}

export function sendChatQuestion(cpId, question, rapportId = null) {
  const payload = { question };
  if (rapportId != null) payload.id_rapport = Number.isFinite(Number(rapportId)) ? Number(rapportId) : rapportId;
  if (cpId != null) payload.cp_id = cpId;
  return request('/api/v1/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}
