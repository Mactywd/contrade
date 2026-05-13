// FilterSidebar component

const { useState: useStateF, useEffect: useEffectF, useMemo: useMemoF } = React;

const FLOOR_LABELS = ['T', '1°', '2°', '3°', '4°', '4°+', 'Ultimo'];
window.FLOOR_LABELS = FLOOR_LABELS;

const DEFAULT_FILTERS = {
  contrade: [],            // array of contrada names; empty = all
  tipo: 'tutti',           // tutti | vendita | affitto
  prezzo_min: '',
  prezzo_max: '',
  size_min: '',
  size_max: '',
  rooms_min: 0,            // 0 = any
  bathrooms_min: 0,
  floor_lo: 0,             // 0=T … 6=Ultimo
  floor_hi: 6,
  sort: 'newest',
};
window.DEFAULT_FILTERS = DEFAULT_FILTERS;

function FloorRangeSlider({ lo, hi, onChange }) {
  const N = 6;
  const loPercent = (lo / N) * 100;
  const hiPercent = (hi / N) * 100;

  const handleLo = (e) => {
    const v = Number(e.target.value);
    onChange(v, Math.max(v, hi));
  };
  const handleHi = (e) => {
    const v = Number(e.target.value);
    onChange(Math.min(lo, v), v);
  };

  const isDefault = lo === 0 && hi === N;
  const rangeLabel = isDefault
    ? 'Qualsiasi'
    : lo === hi
      ? FLOOR_LABELS[lo]
      : `${FLOOR_LABELS[lo]} – ${FLOOR_LABELS[hi]}`;

  return (
    <div className="floor-slider">
      <div className="floor-slider__value">{rangeLabel}</div>
      <div className="floor-slider__track-wrap">
        <div className="floor-slider__track" style={{
          background: `linear-gradient(to right, var(--line) ${loPercent}%, var(--accent) ${loPercent}%, var(--accent) ${hiPercent}%, var(--line) ${hiPercent}%)`
        }}/>
        <input
          type="range" min="0" max={N} step="1"
          value={lo}
          onChange={handleLo}
          className="floor-slider__input"
          style={{ zIndex: lo > hi - 1 ? 5 : 3 }}
        />
        <input
          type="range" min="0" max={N} step="1"
          value={hi}
          onChange={handleHi}
          className="floor-slider__input"
          style={{ zIndex: lo > hi - 1 ? 3 : 5 }}
        />
      </div>
      <div className="floor-slider__labels">
        {FLOOR_LABELS.map((l, i) => (
          <span key={i} className={`floor-slider__tick${i >= lo && i <= hi ? ' is-active' : ''}`}>{l}</span>
        ))}
      </div>
    </div>
  );
}

function FilterSidebar({ filters, setFilters, counts, onClose, mobile = false }) {
  const update = (patch) => setFilters({ ...filters, ...patch });
  const reset = () => setFilters({ ...DEFAULT_FILTERS, tipo: filters.tipo });

  const toggleContrada = (name) => {
    const has = filters.contrade.includes(name);
    update({ contrade: has ? filters.contrade.filter(c => c !== name) : [...filters.contrade, name] });
  };

  const terzi = window.CONTRADE.reduce((acc, c) => {
    (acc[c.terzo] = acc[c.terzo] || []).push(c);
    return acc;
  }, {});

  return (
    <aside className={`filters ${mobile ? 'filters--mobile' : ''}`}>
      {mobile && (
        <div className="filters__header">
          <h2>Filtri</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Chiudi"><Icon.Close width="20" height="20"/></button>
        </div>
      )}

      {/* Tipo */}
      <div className="filter-group">
        <div className="segmented">
          {[
            { v: 'tutti', l: 'Tutti' },
            { v: 'vendita', l: 'Vendita' },
            { v: 'affitto', l: 'Affitto' },
          ].map(o => (
            <button key={o.v} className={`segmented__btn ${filters.tipo === o.v ? 'is-active' : ''}`}
              onClick={() => update({ tipo: o.v })}>{o.l}</button>
          ))}
        </div>
      </div>

      {/* Contrada — prioritario */}
      <div className="filter-group filter-group--contrade">
        <div className="filter-group__head">
          <h3 className="filter-group__title">
            <span className="filter-group__star">★</span> Contrada
          </h3>
          {filters.contrade.length > 0 && (
            <button className="filter-group__clear" onClick={() => update({ contrade: [] })}>
              Tutte ({filters.contrade.length} selez.)
            </button>
          )}
        </div>
        {Object.entries(terzi).map(([terzo, list]) => (
          <div key={terzo} className="terzo">
            <div className="terzo__title">{terzo}</div>
            <div className="terzo__list">
              {list.map(c => {
                const count = counts[c.name] || 0;
                const checked = filters.contrade.includes(c.name);
                const disabled = count === 0;
                return (
                  <label key={c.name} className={`contrada-opt ${checked ? 'is-checked' : ''} ${disabled ? 'is-disabled' : ''}`}>
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={disabled}
                      onChange={() => toggleContrada(c.name)}
                    />
                    <span className="contrada-opt__swatch" style={{ background: c.color }}></span>
                    <span className="contrada-opt__name">{c.name}</span>
                    <span className="contrada-opt__count">{count}</span>
                  </label>
                );
              })}
            </div>
          </div>
        ))}
      </div>

      {/* Prezzo */}
      <div className="filter-group">
        <h3 className="filter-group__title">Prezzo {filters.tipo === 'affitto' ? '(€/mese)' : '(€)'}</h3>
        <div className="range-inputs">
          <input
            className="input"
            type="number"
            placeholder="Da"
            value={filters.prezzo_min}
            onChange={e => update({ prezzo_min: e.target.value })}
          />
          <span className="range-inputs__sep">—</span>
          <input
            className="input"
            type="number"
            placeholder="A"
            value={filters.prezzo_max}
            onChange={e => update({ prezzo_max: e.target.value })}
          />
        </div>
      </div>

      {/* Dimensione */}
      <div className="filter-group">
        <h3 className="filter-group__title">Dimensione (mq)</h3>
        <div className="range-inputs">
          <input className="input" type="number" placeholder="Da" value={filters.size_min}
            onChange={e => update({ size_min: e.target.value })}/>
          <span className="range-inputs__sep">—</span>
          <input className="input" type="number" placeholder="A" value={filters.size_max}
            onChange={e => update({ size_max: e.target.value })}/>
        </div>
      </div>

      {/* Camere */}
      <div className="filter-group">
        <h3 className="filter-group__title">Camere</h3>
        <div className="pill-group">
          {[
            { v: 0, l: 'Qualsiasi' },
            { v: 1, l: '1+' },
            { v: 2, l: '2+' },
            { v: 3, l: '3+' },
            { v: 4, l: '4+' },
          ].map(o => (
            <button key={o.v} className={`pill ${filters.rooms_min === o.v ? 'is-active' : ''}`}
              onClick={() => update({ rooms_min: o.v })}>{o.l}</button>
          ))}
        </div>
      </div>

      {/* Bagni */}
      <div className="filter-group">
        <h3 className="filter-group__title">Bagni</h3>
        <div className="pill-group">
          {[
            { v: 0, l: 'Qualsiasi' },
            { v: 1, l: '1+' },
            { v: 2, l: '2+' },
          ].map(o => (
            <button key={o.v} className={`pill ${filters.bathrooms_min === o.v ? 'is-active' : ''}`}
              onClick={() => update({ bathrooms_min: o.v })}>{o.l}</button>
          ))}
        </div>
      </div>

      {/* Piano */}
      <div className="filter-group">
        <h3 className="filter-group__title">Piano</h3>
        <FloorRangeSlider
          lo={filters.floor_lo}
          hi={filters.floor_hi}
          onChange={(lo, hi) => update({ floor_lo: lo, floor_hi: hi })}
        />
      </div>

      <button className="btn btn--ghost btn--full" onClick={reset}>Cancella filtri</button>
    </aside>
  );
}
window.FilterSidebar = FilterSidebar;
