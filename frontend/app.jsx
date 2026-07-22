// Casa in Contrada — Main App (API-connected)

const { useState, useEffect, useMemo, useRef, useCallback } = React;

const PER_PAGE = 12;

// ---------- Filter persistence ----------
// HomePage unmounts when navigating to a listing detail, so its local filter
// state would be lost on the way back. Persist it in sessionStorage instead, so
// filters survive detail round-trips (and page reloads within the same tab).

const FILTERS_KEY = 'casaincontrada:filters';

function loadFilters() {
  try {
    const raw = sessionStorage.getItem(FILTERS_KEY);
    if (raw) {
      const merged = { ...window.DEFAULT_FILTERS, ...JSON.parse(raw) };
      if (!Array.isArray(merged.contrade)) merged.contrade = [];
      // Clamp the floor range to the current model (0..5) in case of stale storage.
      merged.floor_lo = Math.min(Math.max(merged.floor_lo | 0, 0), 5);
      merged.floor_hi = Math.min(Math.max(merged.floor_hi | 0, merged.floor_lo), 5);
      return merged;
    }
  } catch (e) { /* ignore malformed / unavailable storage */ }
  return window.DEFAULT_FILTERS;
}

function saveFilters(filters) {
  try { sessionStorage.setItem(FILTERS_KEY, JSON.stringify(filters)); } catch (e) { /* ignore */ }
}

// The current page is persisted alongside filters so returning from a listing
// detail restores the page you were on (e.g. page 3), not page 1.
const PAGE_KEY = 'casaincontrada:page';

function loadPage() {
  try {
    const n = parseInt(sessionStorage.getItem(PAGE_KEY), 10);
    if (n >= 1) return n;
  } catch (e) { /* ignore */ }
  return 1;
}

function savePage(page) {
  try { sessionStorage.setItem(PAGE_KEY, String(page)); } catch (e) { /* ignore */ }
}

// ---------- Router (History API) ----------
// Nginx already falls back to index.html (try_files), so /annuncio/<id> is
// served directly; asset URLs in index.html must stay root-absolute for this
// to work from nested paths.

function navigate(to) {
  window.history.pushState(null, '', to);
  window.dispatchEvent(new PopStateEvent('popstate'));
}
window.navigate = navigate;

// SPA navigation on plain left-clicks only — modified clicks (new tab etc.)
// keep native behavior.
function onLinkClick(e) {
  if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  e.preventDefault();
  navigate(e.currentTarget.getAttribute('href'));
}
window.onLinkClick = onLinkClick;

function useRoute() {
  const [path, setPath] = useState(() => {
    // legacy shared links (/#/annuncio/<id>) keep working: normalize on load
    const legacy = (window.location.hash || '').replace(/^#/, '');
    if (legacy && legacy !== '/') {
      window.history.replaceState(null, '', legacy);
      return legacy;
    }
    return window.location.pathname || '/';
  });
  useEffect(() => {
    const onChange = () => setPath(window.location.pathname || '/');
    window.addEventListener('popstate', onChange);
    return () => window.removeEventListener('popstate', onChange);
  }, []);
  if (path === '/' || path === '') return { name: 'home' };
  const m = path.match(/^\/annuncio\/(.+)$/);
  if (m) return { name: 'detail', id: m[1] };
  return { name: 'home' };
}

// ---------- useDebounce ----------

function useDebounce(value, delay) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(t);
  }, [value, delay]);
  return debounced;
}

// ---------- Listing image helper ----------
// Real listings have images as URL strings; placeholder has {seed} objects.

function ListingImage({ images, contrada, label = "foto principale", className = "" }) {
  const first = images && images[0];
  const [failed, setFailed] = useState(false);

  // Reset error state when the source changes (e.g. lightbox navigation reuses this instance).
  useEffect(() => { setFailed(false); }, [first]);

  if (first && typeof first === 'string' && !failed) {
    return (
      <img
        src={window.mediaUrl(first)}
        alt={label}
        className={`placeholder-img ${className}`}
        style={{ objectFit: 'cover', width: '100%', height: '100%' }}
        loading="lazy"
        decoding="async"
        // Portals (esp. Idealista) block hotlinked images by Referer — send none.
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
      />
    );
  }
  const seed = first && typeof first !== 'string' ? (first.seed || 0) : 0;
  return <PlaceholderImage seed={seed} label={failed ? 'foto non disponibile' : label} contrada={contrada} className={className}/>;
}

// ---------- Header ----------

function AppHeader({ total }) {
  return (
    <header className="app-header">
      <div className="app-header__inner">
        <div className="brand">
          <a href="/" onClick={onLinkClick} className="brand__mark">Casa in Contrada</a>
          <a href="https://goldenhourai.it" target="_blank" rel="noopener noreferrer" className="brand__by">
            by GoldenHour AI
          </a>
        </div>
        <div className="app-header__meta">
          {total != null
            ? <span><b>{total}</b> annunci · <b>17</b> contrade</span>
            : <span><b>17</b> contrade</span>
          }
        </div>
      </div>
    </header>
  );
}

// ---------- Footer ----------

function AppFooter() {
  return (
    <footer className="app-footer">
      <div className="app-footer__inner">
        <div>
          <a href="https://goldenhourai.it" target="_blank" rel="noopener noreferrer" className="footer-link">
            Powered by GoldenHour AI
          </a>
        </div>
        <div>Annunci raccolti da Immobiliare.it e Idealista · Nessuna intermediazione</div>
      </div>
    </footer>
  );
}

// ---------- Active filter chips ----------

function ActiveChips({ filters, setFilters }) {
  const chips = [];
  filters.contrade.forEach(name => {
    const c = window.CONTRADA_BY_NAME[name];
    chips.push({
      key: `c-${name}`,
      label: name,
      swatch: c.color,
      remove: () => setFilters({ ...filters, contrade: filters.contrade.filter(x => x !== name) }),
    });
  });
  if (filters.tipo !== 'tutti') chips.push({
    key: 't', label: filters.tipo === 'vendita' ? 'Vendita' : 'Affitto',
    remove: () => setFilters({ ...filters, tipo: 'tutti' }),
  });
  if (filters.prezzo_min || filters.prezzo_max) chips.push({
    key: 'p', label: `€ ${filters.prezzo_min || '*'} – ${filters.prezzo_max || '*'}`,
    remove: () => setFilters({ ...filters, prezzo_min: '', prezzo_max: '' }),
  });
  if (filters.size_min || filters.size_max) chips.push({
    key: 's', label: `${filters.size_min || '*'} – ${filters.size_max || '*'} mq`,
    remove: () => setFilters({ ...filters, size_min: '', size_max: '' }),
  });
  if (filters.rooms_min > 0) chips.push({
    key: 'r', label: `${filters.rooms_min}+ camere`,
    remove: () => setFilters({ ...filters, rooms_min: 0 }),
  });
  if (filters.bathrooms_min > 0) chips.push({
    key: 'b', label: `${filters.bathrooms_min}+ bagni`,
    remove: () => setFilters({ ...filters, bathrooms_min: 0 }),
  });
  if (filters.floor_lo > 0 || filters.floor_hi < 5) {
    const lo = filters.floor_lo, hi = filters.floor_hi;
    const FL = window.FLOOR_LABELS;
    const label = lo === hi ? `Piano: ${FL[lo]}` : `Piano: ${FL[lo]} – ${FL[hi]}`;
    chips.push({
      key: 'fl', label,
      remove: () => setFilters({ ...filters, floor_lo: 0, floor_hi: 5 }),
    });
  }
  if (chips.length === 0) return null;
  return (
    <div className="active-chips">
      {chips.map(ch => (
        <span key={ch.key} className="chip">
          {ch.swatch && <span className="chip__swatch" style={{ background: ch.swatch }}/>}
          {ch.label}
          <button onClick={ch.remove} aria-label="Rimuovi">
            <Icon.Close width="12" height="12"/>
          </button>
        </span>
      ))}
    </div>
  );
}

// ---------- Loading skeleton ----------

function GridSkeleton() {
  return (
    <div className="grid">
      {Array.from({ length: PER_PAGE }).map((_, i) => (
        <div key={i} className="card" style={{ opacity: 0.4, pointerEvents: 'none' }}>
          <div className="card__media" style={{ background: 'var(--ink-5)' }}/>
          <div className="card__body">
            <div style={{ height: 24, background: 'var(--ink-5)', borderRadius: 4, marginBottom: 8 }}/>
            <div style={{ height: 16, background: 'var(--ink-5)', borderRadius: 4, width: '60%' }}/>
          </div>
        </div>
      ))}
    </div>
  );
}

// ---------- ListingCard (overrides window.ListingCard with image-aware version) ----------

function ListingCard({ listing }) {
  return (
    <a href={`/annuncio/${listing.id}`} onClick={onLinkClick} className="card">
      <div className="card__media">
        <ListingImage images={listing.images} contrada={listing.contrada} label="foto principale"/>
        <div className="card__media-top">
          <ContradaBadge contrada={listing.contrada} confidence={listing.contrada_confidence}/>
        </div>
        <div className="card__media-bottom">
          <SourceBadge source={listing.source}/>
        </div>
        <div className="card__media-count">
          {listing.images ? listing.images.length : 0} foto
        </div>
      </div>
      <div className="card__body">
        <div className="card__price-row">
          <PriceDisplay price={listing.price} type={listing.listing_type} perSqm={listing.price_per_sqm} size="sm"/>
          <span className="card__type" data-type={listing.listing_type}>
            {listing.listing_type === 'vendita' ? 'Vendita' : 'Affitto'}
          </span>
        </div>
        <h3 className="card__title">{listing.title}</h3>
        <div className="card__address">{(listing.address_raw || '').replace(', Siena', '').replace(', Siena SI', '')}</div>
        <SpecsBar listing={listing} variant="card"/>
      </div>
    </a>
  );
}

// ---------- HomePage ----------

function HomePage() {
  const [filters, setFilters] = useState(loadFilters);
  const [page, setPage] = useState(loadPage);
  const [drawerOpen, setDrawerOpen] = useState(false);

  // Persist filters + page so they survive navigating into a listing and back.
  useEffect(() => { saveFilters(filters); }, [filters]);
  useEffect(() => { savePage(page); }, [page]);

  const [listings, setListings] = useState([]);
  const [total, setTotal] = useState(null);
  const [totalPages, setTotalPages] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Counts per contrada (from /api/v1/contrade)
  const [counts, setCounts] = useState({});

  // Debounce free-text numeric inputs to avoid firing on every keystroke
  const debouncedFilters = useDebounce(filters, 350);

  // Reset page to 1 when the user changes filters — but NOT on the initial
  // mount, otherwise returning from a detail (fresh mount) would clobber the
  // restored page back to 1.
  const filtersInitialized = useRef(false);
  useEffect(() => {
    if (!filtersInitialized.current) { filtersInitialized.current = true; return; }
    setPage(1);
  }, [filters]);

  // Fetch contrade counts when tipo changes
  useEffect(() => {
    window.API.fetchContrade(filters.tipo)
      .then(data => {
        const c = {};
        data.forEach(d => { c[d.name] = d.count; });
        setCounts(c);
      })
      .catch(() => {});
  }, [filters.tipo]);

  // Fetch listings when debounced filters or page change
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);

    window.API.fetchListings({ ...debouncedFilters, page, per_page: PER_PAGE })
      .then(data => {
        if (cancelled) return;
        setListings(data.listings);
        setTotal(data.total);
        setTotalPages(data.total_pages || 1);
        setLoading(false);
      })
      .catch(err => {
        if (cancelled) return;
        setError(err.message);
        setLoading(false);
      });

    return () => { cancelled = true; };
  }, [debouncedFilters, page]);

  const reset = () => setFilters({ ...window.DEFAULT_FILTERS, tipo: filters.tipo });

  const activeFilterCount =
    filters.contrade.length +
    (filters.tipo !== 'tutti' ? 1 : 0) +
    (filters.prezzo_min || filters.prezzo_max ? 1 : 0) +
    (filters.size_min || filters.size_max ? 1 : 0) +
    (filters.rooms_min > 0 ? 1 : 0) +
    (filters.bathrooms_min > 0 ? 1 : 0) +
    (filters.floor_lo > 0 || filters.floor_hi < 5 ? 1 : 0);

  // Lock body scroll while the mobile filter drawer is open.
  useEffect(() => {
    document.body.style.overflow = drawerOpen ? 'hidden' : '';
    return () => { document.body.style.overflow = ''; };
  }, [drawerOpen]);

  return (
    <>
      {/* <section className="hero">
        <div className="hero__eyebrow">Siena · 17 contrade · 3 terzi</div>
        <h1 className="hero__title">
          Cerca casa <em>per contrada.</em><br/>
          Un solo posto, due portali, zero rumore.
        </h1>
        <p className="hero__sub">
          Annunci di vendita e affitto raccolti automaticamente da Immobiliare.it
          e Idealista, mappati sulle contrade ufficiali. Nessuna intermediazione,
          un click per andare alla fonte.
        </p>
      </section> */}

      <div className="mobile-toolbar">
        <button className="btn btn--ghost mobile-toolbar__btn" onClick={() => setDrawerOpen(true)}>
          <Icon.Filter width="16" height="16"/> Filtri e contrade
          {activeFilterCount > 0 && <span className="mobile-toolbar__count">{activeFilterCount}</span>}
        </button>
      </div>

      <div className="layout">
        <FilterSidebar filters={filters} setFilters={setFilters} counts={counts}/>

        <main>
          <div className="results-head">
            <div className="results-head__count">
              {loading
                ? <span style={{ color: 'var(--ink-3)' }}>Caricamento…</span>
                : <>
                    <b>{total ?? 0}</b> {total === 1 ? 'annuncio trovato' : 'annunci trovati'}
                    {filters.contrade.length === 1 && ` nella contrada ${filters.contrade[0]}`}
                    {filters.contrade.length > 1 && ` in ${filters.contrade.length} contrade`}
                  </>
              }
            </div>
            <div className="sort-wrap">
              <label htmlFor="sort">Ordina</label>
              <div className="select-wrap">
                <select id="sort" className="select" value={filters.sort}
                  onChange={e => setFilters({ ...filters, sort: e.target.value })}>
                  <option value="best">Migliori</option>
                  <option value="newest">Più recenti</option>
                  <option value="price_asc">Prezzo crescente</option>
                  <option value="price_desc">Prezzo decrescente</option>
                  <option value="size_asc">Dimensione</option>
                </select>
                <Icon.Chevron width="14" height="14"/>
              </div>
            </div>
          </div>

          <ActiveChips filters={filters} setFilters={setFilters}/>

          {error && (
            <div style={{ padding: '24px', textAlign: 'center', color: 'var(--ink-3)' }}>
              Errore nel caricamento degli annunci. Riprova tra qualche momento.
            </div>
          )}

          {!error && loading && <GridSkeleton/>}

          {!error && !loading && listings.length === 0 && (
            <EmptyState onReset={reset}/>
          )}

          {!error && !loading && listings.length > 0 && (
            <>
              <div className="grid">
                {listings.map(l => <ListingCard key={l.id} listing={l}/>)}
              </div>
              <Pagination page={page} totalPages={totalPages} onChange={(p) => {
                setPage(p);
                window.scrollTo({ top: 0, behavior: 'smooth' });
              }}/>
            </>
          )}
        </main>
      </div>

      {drawerOpen && (
        <div className="drawer" onClick={(e) => { if (e.target.classList.contains('drawer')) setDrawerOpen(false); }}>
          <div className="drawer__panel">
            <FilterSidebar filters={filters} setFilters={setFilters} counts={counts}
              mobile onClose={() => setDrawerOpen(false)}/>
            <button className="btn btn--primary btn--full" onClick={() => setDrawerOpen(false)}>
              Mostra annunci
            </button>
          </div>
        </div>
      )}
    </>
  );
}

// ---------- Gallery (image-aware) ----------

function Gallery({ listing }) {
  const [lightboxIdx, setLightboxIdx] = useState(null);
  const total = (listing.images || []).length;
  const visible = (listing.images || []).slice(0, 5);

  if (total === 0) {
    return (
      <div className="gallery">
        <div className="gallery__item">
          <PlaceholderImage seed={0} contrada={listing.contrada} label="nessuna foto disponibile"/>
        </div>
      </div>
    );
  }

  return (
    <>
      <div className="gallery">
        {visible.map((img, i) => (
          <div key={i} className="gallery__item" onClick={() => setLightboxIdx(i)}>
            <ListingImage images={[img]} contrada={listing.contrada} label={`foto ${i + 1}`}/>
            {i === 4 && total > 5 && (
              <div className="gallery__more">+{total - 5} foto</div>
            )}
          </div>
        ))}
      </div>

      {lightboxIdx !== null && (
        <Lightbox listing={listing} idx={lightboxIdx} onClose={() => setLightboxIdx(null)}
          onChange={setLightboxIdx}/>
      )}
    </>
  );
}

function Lightbox({ listing, idx, onClose, onChange }) {
  const images = listing.images || [];
  const total = images.length;
  const touchStart = useRef(null);
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
      if (e.key === 'ArrowRight') onChange((idx + 1) % total);
      if (e.key === 'ArrowLeft') onChange((idx - 1 + total) % total);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [idx, total]);

  const onTouchStart = (e) => {
    touchStart.current = { x: e.touches[0].clientX, y: e.touches[0].clientY };
  };
  const onTouchEnd = (e) => {
    if (!touchStart.current) return;
    const dx = e.changedTouches[0].clientX - touchStart.current.x;
    const dy = e.changedTouches[0].clientY - touchStart.current.y;
    touchStart.current = null;
    if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy)) {
      onChange(dx < 0 ? (idx + 1) % total : (idx - 1 + total) % total);
    }
  };

  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 200,
      background: 'rgba(20, 12, 6, 0.92)',
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      flexDirection: 'column', gap: 16, padding: 20,
    }} onClick={onClose}>
      <div style={{
        position: 'relative', width: 'min(1100px, 95vw)', aspectRatio: '16/10', touchAction: 'pan-y',
      }} onClick={(e) => e.stopPropagation()}
        onTouchStart={onTouchStart} onTouchEnd={onTouchEnd}>
        <ListingImage images={[images[idx]]} contrada={listing.contrada} label={`foto ${idx + 1} di ${total}`}/>
        <button className="icon-btn" style={{
          position: 'absolute', top: 12, right: 12, background: 'rgba(255,255,255,0.95)', border: 'none',
        }} onClick={onClose}><Icon.Close width="20" height="20"/></button>
        <button className="icon-btn lightbox__arrow lightbox__arrow--left"
          onClick={() => onChange((idx - 1 + total) % total)}><Icon.ChevronL width="20" height="20"/></button>
        <button className="icon-btn lightbox__arrow lightbox__arrow--right"
          onClick={() => onChange((idx + 1) % total)}><Icon.ChevronR width="20" height="20"/></button>
      </div>
      <div style={{
        color: 'rgba(255,255,255,0.7)', fontFamily: 'var(--font-mono)',
        fontSize: 11, letterSpacing: '0.1em', textTransform: 'uppercase',
      }}>{idx + 1} / {total}</div>
    </div>
  );
}

// ---------- DetailPage ----------

function DetailPage({ id }) {
  const [listing, setListing] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [descExpanded, setDescExpanded] = useState(false);

  useEffect(() => {
    setLoading(true);
    setError(null);
    window.API.fetchListing(id)
      .then(data => { setListing(data); setLoading(false); })
      .catch(err => { setError(err.message); setLoading(false); });
  }, [id]);

  if (loading) {
    return (
      <div className="detail">
        <a href="/" onClick={onLinkClick} className="back-link">
          <Icon.ChevronL width="14" height="14"/> Torna alla ricerca
        </a>
        <div style={{ padding: '48px 0', textAlign: 'center', color: 'var(--ink-3)' }}>
          Caricamento annuncio…
        </div>
      </div>
    );
  }

  if (error || !listing) {
    return (
      <div className="detail">
        <a href="/" onClick={onLinkClick} className="back-link">
          <Icon.ChevronL width="14" height="14"/> Torna alla ricerca
        </a>
        <EmptyState/>
      </div>
    );
  }

  const sourceName = listing.source === 'idealista' ? 'Idealista' : 'Immobiliare.it';

  return (
    <div className="detail">
      <a href="/" onClick={onLinkClick} className="back-link">
        <Icon.ChevronL width="14" height="14"/> Torna alla ricerca
      </a>

      <Gallery listing={listing}/>

      <div className="detail-layout">
        <div className="detail-main">
          <header className="detail-header">
            <div className="detail-header__meta">
              <ContradaBadge contrada={listing.contrada} confidence={listing.contrada_confidence} size="lg"/>
              <span className="detail-header__type">
                {listing.listing_type === 'vendita' ? 'Vendita' : 'Affitto'}
              </span>
              <SourceBadge source={listing.source}/>
            </div>
            <h1>{listing.title}</h1>
            <div className="detail-header__address">{listing.address_raw}</div>
            {listing.contrada_confidence === 'uncertain' && (
              <div style={{
                display: 'inline-flex', alignItems: 'flex-start', gap: 10,
                padding: '12px 16px', background: 'var(--accent-soft)',
                borderRadius: 'var(--radius)', fontSize: 13, color: 'var(--accent)',
              }}>
                <Icon.Warning width="18" height="18" style={{ marginTop: 1, flexShrink: 0 }}/>
                <div>
                  {listing.contrada_candidates && listing.contrada_candidates.length >= 2 ? (
                    <>
                      <b>Zona di confine</b> tra {listing.contrada_candidates.join(' e ')}.
                      L'attribuzione è basata sull'indirizzo ma potrebbe non essere precisa.
                    </>
                  ) : (
                    <>
                      <b>Zona di confine</b> tra più contrade. L'attribuzione è basata sull'indirizzo
                      ma potrebbe non essere precisa.
                    </>
                  )}
                </div>
              </div>
            )}
          </header>

          <div className="stats-grid">
            <div className="stat">
              <span className="stat__label">Superficie</span>
              <span className="stat__value">{listing.size ?? '—'}</span>
              <span className="stat__sub">mq</span>
            </div>
            <div className="stat">
              <span className="stat__label">Camere</span>
              <span className="stat__value">{listing.rooms ?? '—'}</span>
              <span className="stat__sub">{listing.rooms === 1 ? 'camera' : 'camere'}</span>
            </div>
            <div className="stat">
              <span className="stat__label">Bagni</span>
              <span className="stat__value">{listing.bathrooms ?? '—'}</span>
              <span className="stat__sub">{listing.bathrooms === 1 ? 'bagno' : 'bagni'}</span>
            </div>
            <div className="stat">
              <span className="stat__label">Piano</span>
              <span className="stat__value">
                {listing.floor == null ? '—' : listing.floor === 0 ? 'T' : listing.floor}
                {listing.floor_total != null && <span style={{ fontSize: 18, color: 'var(--ink-3)' }}>/{listing.floor_total}</span>}
              </span>
              <span className="stat__sub">{listing.floor === 0 ? 'terra' : listing.floor_total ? `di ${listing.floor_total}` : ''}</span>
            </div>
          </div>

          {listing.description && (
            <section className="section">
              <h2 className="section__title">Descrizione</h2>
              <div className={`description ${!descExpanded ? 'is-collapsed' : ''}`}>
                {listing.description}
              </div>
              {!descExpanded && (
                <button className="read-more" onClick={() => setDescExpanded(true)}>
                  Leggi tutto →
                </button>
              )}
            </section>
          )}

          {listing.features && listing.features.length > 0 && (
            <section className="section">
              <h2 className="section__title">Caratteristiche</h2>
              <div className="features">
                {listing.features.map(f => (
                  <span key={f} className="feature">{f}</span>
                ))}
              </div>
            </section>
          )}

          <section className="section">
            <h2 className="section__title">Tracciamento</h2>
            <div className="detail-meta">
              <div>Rilevato per la prima volta: <b>{formatDateLong(listing.first_seen_at)}</b></div>
              <div>Ultimo aggiornamento: <b>{formatDateLong(listing.scraped_at)}</b></div>
              <div>Fonte: <b>{sourceName}</b></div>
            </div>
          </section>
        </div>

        <aside className="detail-aside">
          <div className="cta-card">
            <div className="cta-card__price-row">
              <PriceDisplay price={listing.price} type={listing.listing_type}
                perSqm={listing.price_per_sqm} size="md"/>
            </div>
            <div className="cta-card__source">
              Annuncio originale su <b>{sourceName}</b>
            </div>
            <a className="btn btn--primary btn--lg" href={listing.source_url}
              target="_blank" rel="noopener noreferrer">
              Vedi su {sourceName}
              <Icon.External width="15" height="15"/>
            </a>
            <div className="cta-card__disclaimer">
              Sarai reindirizzato al portale originale.<br/>
              Casa in Contrada non gestisce trattative o contatti.
            </div>
          </div>
        </aside>
      </div>

      <div className="mobile-cta">
        <PriceDisplay price={listing.price} type={listing.listing_type} size="md"/>
        <a className="btn btn--primary" href={listing.source_url}
          target="_blank" rel="noopener noreferrer">
          Vedi su {sourceName} <Icon.External width="14" height="14"/>
        </a>
      </div>
    </div>
  );
}

// ---------- App ----------

function App() {
  const route = useRoute();
  const [headerTotal, setHeaderTotal] = useState(null);

  useEffect(() => {
    if (route.name === 'detail') window.scrollTo(0, 0);
  }, [route.name, route.id]);

  // Fetch total count for header display
  useEffect(() => {
    window.API.fetchListings({ per_page: 1 })
      .then(data => setHeaderTotal(data.total))
      .catch(() => {});
  }, []);

  return (
    <>
      <AppHeader total={headerTotal}/>
      {route.name === 'home' && <HomePage/>}
      {route.name === 'detail' && <DetailPage id={route.id}/>}
      <AppFooter/>
    </>
  );
}

ReactDOM.createRoot(document.getElementById('root')).render(<App/>);
