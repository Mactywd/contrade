// Shared components for Casa in Contrada

const { useState, useEffect, useMemo, useRef, useCallback } = React;

// ---------- Utilities ----------

const formatPrice = (price, type) => {
  if (price == null) return "—";
  const formatted = new Intl.NumberFormat('it-IT').format(price);
  return type === 'affitto' ? `€ ${formatted}/mese` : `€ ${formatted}`;
};

const formatRelative = (iso) => {
  const d = new Date(iso);
  const diff = Date.now() - d.getTime();
  const days = Math.floor(diff / (1000 * 60 * 60 * 24));
  const hours = Math.floor(diff / (1000 * 60 * 60));
  if (days === 0 && hours < 1) return "Visto poco fa";
  if (days === 0) return `Visto ${hours}h fa`;
  if (days === 1) return "Visto 1 giorno fa";
  if (days < 7) return `Visto ${days} giorni fa`;
  if (days < 30) return `Visto ${Math.floor(days / 7)} settimane fa`;
  return `Visto ${Math.floor(days / 30)} mesi fa`;
};

const formatDateLong = (iso) => {
  const d = new Date(iso);
  return d.toLocaleDateString('it-IT', { day: 'numeric', month: 'long', year: 'numeric' });
};

window.formatPrice = formatPrice;
window.formatRelative = formatRelative;
window.formatDateLong = formatDateLong;

// ---------- Placeholder image (striped SVG, monospace caption) ----------

function PlaceholderImage({ seed = 0, label = "photo", className = "", contrada }) {
  const c = window.CONTRADA_BY_NAME[contrada];
  const accent = c ? c.color : "#a89882";
  // Deterministic pseudo-random pattern
  const hueShift = (seed * 37) % 30;
  const tone = ((seed * 13) % 12) - 6;
  const bg = `oklch(${85 + tone * 0.4}% 0.012 ${60 + hueShift})`;
  const stripe = `oklch(${78 + tone * 0.4}% 0.018 ${55 + hueShift})`;
  return (
    <div className={`placeholder-img ${className}`} style={{
      background: `repeating-linear-gradient(135deg, ${bg} 0 14px, ${stripe} 14px 28px)`,
    }}>
      <div className="placeholder-img__label">
        <span className="placeholder-img__dot" style={{ background: accent }}></span>
        <span>{label}</span>
        <span className="placeholder-img__seed">#{String(seed).padStart(3, '0')}</span>
      </div>
    </div>
  );
}
window.PlaceholderImage = PlaceholderImage;

// ---------- Icons (minimal inline) ----------

const Icon = {
  Size: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" {...p}><path d="M3 3h7v7M21 21h-7v-7M3 3l7 7M21 21l-7-7"/></svg>,
  Rooms: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" {...p}><path d="M3 21V8l9-5 9 5v13M3 21h18M9 21v-7h6v7"/></svg>,
  Bath: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" {...p}><path d="M3 12h18v3a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4v-3zM6 12V6a2 2 0 0 1 2-2h2M19 19l1 2M5 19l-1 2"/></svg>,
  Floor: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" {...p}><path d="M3 20h6v-5h6v-5h6V5"/></svg>,
  Search: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" {...p}><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>,
  Warning: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" {...p}><path d="M12 3 2 21h20L12 3zM12 10v5M12 18v.5"/></svg>,
  Chevron: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" {...p}><path d="m6 9 6 6 6-6"/></svg>,
  ChevronL: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" {...p}><path d="m15 6-6 6 6 6"/></svg>,
  ChevronR: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" {...p}><path d="m9 6 6 6-6 6"/></svg>,
  Close: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" {...p}><path d="M6 6l12 12M18 6 6 18"/></svg>,
  Filter: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" {...p}><path d="M3 5h18M6 12h12M10 19h4"/></svg>,
  External: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" {...p}><path d="M14 4h6v6M20 4 10 14M19 14v6H4V5h6"/></svg>,
  Home: (p) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.4" {...p}><path d="M3 12 12 4l9 8v9h-6v-6H9v6H3z"/></svg>,
};
window.Icon = Icon;

// ---------- ContradaBadge ----------

// Two-tone square swatch (contrada's two field colors, split diagonally,
// ringed by the trim/"lista" color). Accepts a contrada object or name.
function ContradaSwatch({ contrada, className = "" }) {
  const c = typeof contrada === 'string' ? window.CONTRADA_BY_NAME[contrada] : contrada;
  if (!c) {
    return <span className={`contrada-opt__swatch ${className}`} style={{ background: 'var(--line-2)' }}/>;
  }
  const [a, b] = c.colors || [c.color, c.color];
  return (
    <span className={`contrada-opt__swatch ${className}`} style={{
      background: `linear-gradient(135deg, ${a} 0 50%, ${b} 50% 100%)`,
      boxShadow: `0 0 0 1.5px ${c.trim || 'rgba(0,0,0,0.12)'}, 0 0 0 2.5px rgba(0,0,0,0.10)`,
      border: 'none',
    }}/>
  );
}
window.ContradaSwatch = ContradaSwatch;

// ---------- ContradaBadge ----------

function ContradaBadge({ contrada, size = "sm", confidence = "certain" }) {
  const c = window.CONTRADA_BY_NAME[contrada];
  if (!c) {
    if (confidence !== 'uncertain') return null;
    return (
      <span className={`contrada-badge contrada-badge--${size} contrada-badge--unknown`}>
        <span className="contrada-badge__name">Zona di Confine</span>
      </span>
    );
  }
  const fields = c.colors || [c.color, c.color];
  // Dot = the field color that is NOT the dominant background, so bg + dot show both colors.
  const other = c.color === fields[0] ? fields[1] : fields[0];
  const cls = `contrada-badge contrada-badge--${size}${confidence === 'uncertain' ? ' contrada-badge--uncertain' : ''}`;
  return (
    <span className={cls} style={{
      background: c.color,
      color: c.text,
      boxShadow: `inset 0 0 0 1.5px ${c.trim || 'rgba(0,0,0,0.15)'}, 0 1px 3px rgba(0,0,0,0.14)`,
    }}>
      <span className="contrada-badge__dot" style={{ background: other, boxShadow: '0 0 0 1px rgba(0,0,0,0.22)' }}></span>
      <span className="contrada-badge__name">
        {c.name}{confidence === 'uncertain' ? ' · Zona di Confine' : ''}
      </span>
      {confidence === 'uncertain' && (
        <span className="contrada-badge__warn" title="Zona di confine tra più contrade">
          <Icon.Warning width="11" height="11"/>
        </span>
      )}
    </span>
  );
}
window.ContradaBadge = ContradaBadge;

// ---------- SourceBadge ----------

function SourceBadge({ source }) {
  const label = source === 'idealista' ? 'idealista' : 'immobiliare.it';
  return (
    <span className={`source-badge source-badge--${source}`}>
      <span className="source-badge__square"></span>
      {label}
    </span>
  );
}
window.SourceBadge = SourceBadge;

// ---------- PriceDisplay ----------

function PriceDisplay({ price, type, perSqm, size = "md" }) {
  return (
    <div className={`price price--${size}`}>
      <div className="price__main">
        <span className="price__currency">€</span>
        <span className="price__value">{new Intl.NumberFormat('it-IT').format(price)}</span>
        {type === 'affitto' && <span className="price__suffix">/mese</span>}
      </div>
      {perSqm && type === 'vendita' && (
        <div className="price__sqm">€ {new Intl.NumberFormat('it-IT').format(perSqm)}/mq</div>
      )}
    </div>
  );
}
window.PriceDisplay = PriceDisplay;

// ---------- SpecsBar ----------

function SpecsBar({ listing, variant = "card" }) {
  const items = [
    { icon: <Icon.Size width="14" height="14"/>, label: `${listing.size} mq` },
    { icon: <Icon.Rooms width="14" height="14"/>, label: `${listing.rooms} ${listing.rooms === 1 ? 'camera' : 'camere'}` },
    { icon: <Icon.Bath width="14" height="14"/>, label: `${listing.bathrooms} ${listing.bathrooms === 1 ? 'bagno' : 'bagni'}` },
  ];
  if (listing.floor != null) {
    const fl = listing.floor === 0 ? 'Terra' : `${listing.floor}°`;
    items.push({ icon: <Icon.Floor width="14" height="14"/>, label: `${fl} piano` });
  }
  return (
    <ul className={`specs specs--${variant}`}>
      {items.map((it, i) => (
        <li key={i} className="specs__item">
          <span className="specs__icon">{it.icon}</span>
          <span>{it.label}</span>
        </li>
      ))}
    </ul>
  );
}
window.SpecsBar = SpecsBar;

// ---------- ListingCard ----------

function ListingCard({ listing }) {
  return (
    <a href={`#/annuncio/${listing.id}`} className="card">
      <div className="card__media">
        <PlaceholderImage seed={listing.images[0]?.seed || 0} label="foto principale" contrada={listing.contrada}/>
        <div className="card__media-top">
          <ContradaBadge contrada={listing.contrada} confidence={listing.contrada_confidence}/>
        </div>
        <div className="card__media-bottom">
          <SourceBadge source={listing.source}/>
        </div>
        <div className="card__media-count">
          {listing.images.length} foto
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
        <div className="card__address">{listing.address_raw.replace(', Siena', '')}</div>
        <SpecsBar listing={listing} variant="card"/>
        <div className="card__footer">
          <span className="card__date">{formatRelative(listing.scraped_at)}</span>
        </div>
      </div>
    </a>
  );
}
window.ListingCard = ListingCard;

// ---------- EmptyState ----------

function EmptyState({ onReset }) {
  return (
    <div className="empty">
      <div className="empty__icon">
        <svg viewBox="0 0 64 64" fill="none" stroke="currentColor" strokeWidth="1.2">
          <path d="M8 32 32 12l24 20v22H8z"/>
          <path d="M24 54V36h16v18"/>
          <circle cx="44" cy="26" r="8"/>
          <path d="M50 32l6 6"/>
        </svg>
      </div>
      <h3>Nessun annuncio trovato</h3>
      <p>Nessun annuncio in questa contrada con questi criteri.<br/>Prova a modificare i filtri.</p>
      {onReset && (
        <button className="btn btn--ghost" onClick={onReset}>Cancella filtri</button>
      )}
    </div>
  );
}
window.EmptyState = EmptyState;

// ---------- Pagination ----------

function Pagination({ page, totalPages, onChange }) {
  if (totalPages <= 1) return null;
  const pages = [];
  const add = (n) => pages.push(n);
  add(1);
  if (page > 3) add('...');
  for (let i = Math.max(2, page - 1); i <= Math.min(totalPages - 1, page + 1); i++) add(i);
  if (page < totalPages - 2) add('...');
  if (totalPages > 1) add(totalPages);

  return (
    <nav className="pagination">
      <button className="pagination__btn" disabled={page === 1} onClick={() => onChange(page - 1)}>
        <Icon.ChevronL width="14" height="14"/> Precedente
      </button>
      <div className="pagination__pages">
        {pages.map((p, i) => p === '...' ? (
          <span key={`e${i}`} className="pagination__ellipsis">…</span>
        ) : (
          <button key={p} className={`pagination__num ${p === page ? 'is-active' : ''}`} onClick={() => onChange(p)}>{p}</button>
        ))}
      </div>
      <button className="pagination__btn" disabled={page === totalPages} onClick={() => onChange(page + 1)}>
        Successiva <Icon.ChevronR width="14" height="14"/>
      </button>
    </nav>
  );
}
window.Pagination = Pagination;
