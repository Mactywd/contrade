// Self-contained test of the media-URL resolution rule (no bundler).
const MEDIA_CACHE_VERSION = '1';
function makeMediaUrl(API_BASE) {
  return function (value) {
    if (typeof value !== 'string' || !value.startsWith('/media/')) return value;
    const base = API_BASE.replace(/\/api\/v1\/?$/, '');
    return base + value + '?v=' + MEDIA_CACHE_VERSION;
  };
}

const assert = require('assert');

// same-origin (dev/staging) — relative path + cache-bust query
let m = makeMediaUrl('/api/v1');
assert.strictEqual(m('/media/idealista/x.jpg'), '/media/idealista/x.jpg?v=1');

// split-prod (absolute API base) — resolved against API host + cache-bust query
m = makeMediaUrl('https://api.contrade.goldenhourai.it/api/v1');
assert.strictEqual(m('/media/immobiliare/y.png'), 'https://api.contrade.goldenhourai.it/media/immobiliare/y.png?v=1');

// pass-through for external/uncached URLs (unchanged, no query appended)
assert.strictEqual(m('https://pwm.im-cdn.it/image/1/m-c.jpg'), 'https://pwm.im-cdn.it/image/1/m-c.jpg');

console.log('media-url: OK');
