// Casa in Contrada — data layer
// Static reference data (colors, names) + async API helpers

const API_BASE = (window.__CONFIG__ && window.__CONFIG__.API_BASE) || '/api/v1';

// Cached images are stored as relative "/media/..." paths (env-agnostic).
// Resolve them against the API host so they load in the split-prod setup where
// the frontend and backend are on different origins. Non-/media values (an
// external, not-yet-cached URL) pass through unchanged.
// ?v= busts the CDN edge cache for cached images. Bump it if a stored file is
// ever re-fetched under the same content-hash path (or to flush a bad cache
// entry — e.g. the CDN once cached webp as text/plain before the backend
// registered the mime type). StaticFiles ignores the query.
window.MEDIA_CACHE_VERSION = '1';
window.mediaUrl = function (value) {
  if (typeof value !== 'string' || !value.startsWith('/media/')) return value;
  const base = API_BASE.replace(/\/api\/v1\/?$/, '');
  return base + value + '?v=' + window.MEDIA_CACHE_VERSION;
};

// Colori ufficiali delle 17 contrade (fonte: ilpalio.org/colori_contrade.htm).
// Ogni contrada ha due colori di campo (`colors`) + una bordatura/lista (`trim`).
// `color` = colore dominante usato come sfondo del badge; `text` = testo leggibile su di esso.
window.CONTRADE = [
  // Terzo di Città
  { name: "Aquila",       terzo: "Terzo di Città",       color: "#f2c230", text: "#1a1a1a", colors: ["#f2c230", "#1a1a1a"], trim: "#17a5b8" }, // giallo oro e nero, liste turchine
  { name: "Chiocciola",   terzo: "Terzo di Città",       color: "#c21d2c", text: "#ffffff", colors: ["#c21d2c", "#f2c230"], trim: "#17a5b8" }, // rosso e giallo, liste turchine
  { name: "Onda",         terzo: "Terzo di Città",       color: "#3e8fc4", text: "#ffffff", colors: ["#ffffff", "#3e8fc4"], trim: "#3e8fc4" }, // bianco e celeste
  { name: "Pantera",      terzo: "Terzo di Città",       color: "#5aa9d6", text: "#0f2b3d", colors: ["#c21d2c", "#5aa9d6"], trim: "#ffffff" }, // rosso e celeste, liste bianche
  { name: "Selva",        terzo: "Terzo di Città",       color: "#2e7d46", text: "#ffffff", colors: ["#2e7d46", "#e8632a"], trim: "#ffffff" }, // verde e arancio, liste bianche
  { name: "Tartuca",      terzo: "Terzo di Città",       color: "#f2c230", text: "#1a1a1a", colors: ["#f2c230", "#2e6db4"], trim: "#2e6db4" }, // giallo e azzurro

  // Terzo di San Martino
  { name: "Civetta",      terzo: "Terzo di San Martino", color: "#1f1f1f", text: "#f4ead5", colors: ["#1f1f1f", "#c21d2c"], trim: "#ffffff" }, // nero e rosso, liste bianche
  { name: "Leocorno",     terzo: "Terzo di San Martino", color: "#e8632a", text: "#ffffff", colors: ["#ffffff", "#e8632a"], trim: "#3e8fc4" }, // bianco e arancio, liste azzurre
  { name: "Nicchio",      terzo: "Terzo di San Martino", color: "#2e6db4", text: "#ffffff", colors: ["#2e6db4", "#f2c230"], trim: "#c21d2c" }, // azzurro, liste rosse e gialle
  { name: "Torre",        terzo: "Terzo di San Martino", color: "#7a1f3d", text: "#ffffff", colors: ["#7a1f3d", "#2e6db4"], trim: "#ffffff" }, // rosso cremisi, liste bianche e blu
  { name: "Valdimontone", terzo: "Terzo di San Martino", color: "#c0392c", text: "#ffffff", colors: ["#c0392c", "#f2c230"], trim: "#ffffff" }, // giallo e rosso, listati di bianco

  // Terzo di Camollia
  { name: "Bruco",        terzo: "Terzo di Camollia",    color: "#2e7d46", text: "#ffffff", colors: ["#f2c230", "#2e7d46"], trim: "#17a5b8" }, // giallo e verde, liste turchine
  { name: "Drago",        terzo: "Terzo di Camollia",    color: "#b5486a", text: "#ffffff", colors: ["#d9738e", "#2e7d46"], trim: "#f2c230" }, // rosa antico e verde, liste gialle
  { name: "Giraffa",      terzo: "Terzo di Camollia",    color: "#c21d2c", text: "#ffffff", colors: ["#c21d2c", "#ffffff"], trim: "#c21d2c" }, // rosso e bianco
  { name: "Istrice",      terzo: "Terzo di Camollia",    color: "#f4ead5", text: "#1a1a1a", colors: ["#ffffff", "#2e6db4"], trim: "#c21d2c" }, // bianco con arabeschi rossi, neri e blu
  { name: "Lupa",         terzo: "Terzo di Camollia",    color: "#1f1f1f", text: "#ffffff", colors: ["#ffffff", "#1f1f1f"], trim: "#e8632a" }, // bianco e nero, liste arancio
  { name: "Oca",          terzo: "Terzo di Camollia",    color: "#1e7a4c", text: "#ffffff", colors: ["#ffffff", "#1e7a4c"], trim: "#c21d2c" }, // bianco e verde, liste rosse
];

window.CONTRADA_BY_NAME = Object.fromEntries(window.CONTRADE.map(c => [c.name, c]));

// ---------- API helpers ----------

async function apiFetch(path, params = {}) {
  const url = new URL(API_BASE + path, window.location.origin);
  Object.entries(params).forEach(([k, v]) => {
    if (v !== null && v !== undefined && v !== '') url.searchParams.set(k, v);
  });
  const res = await fetch(url.toString());
  if (!res.ok) throw new Error(`API error ${res.status}: ${path}`);
  return res.json();
}

window.API = {
  /**
   * Fetches paginated listings with server-side filtering.
   * Returns { listings, total, page, per_page, total_pages }
   */
  async fetchListings({ contrade = [], tipo, prezzo_min, prezzo_max, size_min, size_max,
    rooms_min, bathrooms_min, floor_lo = 0, floor_hi = 5, source, sort = 'newest', page = 1, per_page = 12 } = {}) {
    const params = { sort, page, per_page };
    if (contrade.length > 0) params.contrada = contrade.join(',');
    if (tipo && tipo !== 'tutti') params.tipo = tipo;
    if (prezzo_min) params.prezzo_min = prezzo_min;
    if (prezzo_max) params.prezzo_max = prezzo_max;
    if (size_min) params.size_min = size_min;
    if (size_max) params.size_max = size_max;
    if (rooms_min > 0) params.rooms_min = rooms_min;
    if (bathrooms_min > 0) params.bathrooms_min = bathrooms_min;
    // floor_lo/hi index: 0=T, 1=1°, 2=2°, 3=3°, 4=4°, 5=4°+ (nessun tetto superiore)
    if (floor_lo > 0) params.floor_min = floor_lo === 5 ? 4 : floor_lo;
    if (floor_hi < 5) params.floor_max = floor_hi;
    if (source) params.source = source;
    return apiFetch('/listings', params);
  },

  /** Fetches a single listing by id. */
  async fetchListing(id) {
    return apiFetch(`/listings/${id}`);
  },

  /**
   * Fetches contrade with listing counts.
   * Returns [{ name, terzo, count }]
   */
  async fetchContrade(tipo) {
    // Pass tipo filter so counts reflect the current type selection
    const params = {};
    if (tipo && tipo !== 'tutti') params.tipo = tipo;
    return apiFetch('/contrade', params);
  },
};
