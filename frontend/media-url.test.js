// Self-contained test of the media-URL resolution rule (no bundler).
function makeMediaUrl(API_BASE) {
  return function (value) {
    if (typeof value !== 'string' || !value.startsWith('/media/')) return value;
    const base = API_BASE.replace(/\/api\/v1\/?$/, '');
    return base + value;
  };
}

const assert = require('assert');

// same-origin (dev/staging)
let m = makeMediaUrl('/api/v1');
assert.strictEqual(m('/media/idealista/x.jpg'), '/media/idealista/x.jpg');

// split-prod (absolute API base)
m = makeMediaUrl('https://api.contrade.goldenhourai.it/api/v1');
assert.strictEqual(m('/media/immobiliare/y.png'), 'https://api.contrade.goldenhourai.it/media/immobiliare/y.png');

// pass-through for external/uncached URLs
assert.strictEqual(m('https://pwm.im-cdn.it/image/1/m-c.jpg'), 'https://pwm.im-cdn.it/image/1/m-c.jpg');

console.log('media-url: OK');
