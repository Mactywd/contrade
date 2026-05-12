// FilterSidebar component

const { useState: useStateF, useEffect: useEffectF, useMemo: useMemoF } = React;

const DEFAULT_FILTERS = {
  contrade: [],            // array of contrada names; empty = all
  tipo: 'tutti',           // tutti | vendita | affitto
  prezzo_min: '',
  prezzo_max: '',
  size_min: '',
  size_max: '',
  rooms_min: 0,            // 0 = any
  bathrooms_min: 0,
  floor: 'any',            // any | terra | 1-3 | 4+ | ultimo
  sort: 'newest',
};
window.DEFAULT_FILTERS = DEFAULT_FILTERS;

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
        <div className="select-wrap">
          <select className="select" value={filters.floor} onChange={e => update({ floor: e.target.value })}>
            <option value="any">Qualsiasi</option>
            <option value="terra">Piano terra</option>
            <option value="1-3">1° – 3° piano</option>
            <option value="4+">4° piano e oltre</option>
            <option value="ultimo">Ultimo piano</option>
          </select>
          <Icon.Chevron width="14" height="14"/>
        </div>
      </div>

      <button className="btn btn--ghost btn--full" onClick={reset}>Cancella filtri</button>
    </aside>
  );
}
window.FilterSidebar = FilterSidebar;
