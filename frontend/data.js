// Contrade Casa — data layer
// Static reference data (colors, names) + async API helpers

const API_BASE = (window.__CONFIG__ && window.__CONFIG__.API_BASE) || '/api/v1';

// Palette delle 17 contrade (non basata su stemmi/loghi reali)
window.CONTRADE = [
  { name: "Aquila",       terzo: "Terzo di Città",       color: "#1f4068", text: "#ffffff" },
  { name: "Chiocciola",   terzo: "Terzo di Città",       color: "#d4a574", text: "#2a1a08" },
  { name: "Onda",         terzo: "Terzo di Città",       color: "#4a90c2", text: "#ffffff" },
  { name: "Pantera",      terzo: "Terzo di Città",       color: "#b04848", text: "#ffffff" },
  { name: "Selva",        terzo: "Terzo di Città",       color: "#3d6b3d", text: "#ffffff" },
  { name: "Tartuca",      terzo: "Terzo di Città",       color: "#e8c547", text: "#2a1a08" },

  { name: "Civetta",      terzo: "Terzo di San Martino", color: "#2b2b2b", text: "#f4ead5" },
  { name: "Leocorno",     terzo: "Terzo di San Martino", color: "#8e6fb3", text: "#ffffff" },
  { name: "Nicchio",      terzo: "Terzo di San Martino", color: "#c95a8e", text: "#ffffff" },
  { name: "Torre",        terzo: "Terzo di San Martino", color: "#7a3f1f", text: "#ffffff" },
  { name: "Valdimontone", terzo: "Terzo di San Martino", color: "#c0394c", text: "#ffffff" },

  { name: "Bruco",        terzo: "Terzo di Camollia",    color: "#7da34a", text: "#ffffff" },
  { name: "Drago",        terzo: "Terzo di Camollia",    color: "#a83d3d", text: "#ffffff" },
  { name: "Giraffa",      terzo: "Terzo di Camollia",    color: "#d96b3a", text: "#ffffff" },
  { name: "Istrice",      terzo: "Terzo di Camollia",    color: "#5a5a5a", text: "#f4ead5" },
  { name: "Lupa",         terzo: "Terzo di Camollia",    color: "#1f1f1f", text: "#e8c547" },
  { name: "Oca",          terzo: "Terzo di Camollia",    color: "#1a5a4a", text: "#ffffff" },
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
    rooms_min, bathrooms_min, floor_lo = 0, floor_hi = 6, source, sort = 'newest', page = 1, per_page = 12 } = {}) {
    const params = { sort, page, per_page };
    if (contrade.length > 0) params.contrada = contrade.join(',');
    if (tipo && tipo !== 'tutti') params.tipo = tipo;
    if (prezzo_min) params.prezzo_min = prezzo_min;
    if (prezzo_max) params.prezzo_max = prezzo_max;
    if (size_min) params.size_min = size_min;
    if (size_max) params.size_max = size_max;
    if (rooms_min > 0) params.rooms_min = rooms_min;
    if (bathrooms_min > 0) params.bathrooms_min = bathrooms_min;
    // floor_lo: 0=T,1=1°,2=2°,3=3°,4=4°,5=4°+,6=Ultimo(client-side)
    // floor_hi: same; 5=4°+(no upper cap), 6=Ultimo(client-side)
    if (floor_lo > 0 && floor_lo < 6) params.floor_min = floor_lo === 5 ? 4 : floor_lo;
    if (floor_hi < 5) params.floor_max = floor_hi;
    // floor_lo===6 (only Ultimo) and floor_hi===6 are handled client-side post-fetch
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
