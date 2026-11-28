// Node v24.15.0's zlib rejects vercel.com's gzip responses ("invalid
// literal/lengths set"; Python decodes the same bytes). Ask every server for
// an uncompressed body so the Vercel CLI never has to inflate one.
const http = require('http'), https = require('https');
for (const mod of [http, https]) {
  const orig = mod.request;
  mod.request = function (...args) {
    const req = orig.apply(this, args);
    try { if (!req.headersSent) req.setHeader('Accept-Encoding', 'identity'); } catch (e) { /* sent already */ }
    return req;
  };
  mod.get = function (...args) { const req = mod.request(...args); req.end(); return req; };
}
