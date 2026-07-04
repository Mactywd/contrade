// Runtime configuration del frontend.
// In dev/staging questo file viene servito così com'è (API_BASE vuota = same-origin).
// Nell'immagine di produzione (contrade-frontend) viene RIGENERATO all'avvio del
// container dall'env var API_BASE_URL (vedi frontend/docker-entrypoint-config.sh).
window.__CONFIG__ = { API_BASE: "" };
