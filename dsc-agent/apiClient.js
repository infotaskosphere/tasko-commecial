'use strict';

const https = require('https');
const http  = require('http');
const config = require('./config');

// Called when the backend answers 401 (the computer was disconnected).
let onUnauthorized = null;
function setOnUnauthorized(fn) { onUnauthorized = fn; }

function post(path, body, token) { return request('POST', path, body, token); }
function get(path, token) { return request('GET', path, undefined, token); }

function request(method, path, body, token, opts = {}) {
  return new Promise((resolve, reject) => {
    const data = body === undefined ? '' : JSON.stringify(body);
    let baseUrl = config.BACKEND_URL;
    if (!baseUrl.startsWith('http')) baseUrl = 'https://' + baseUrl;
    const url = new URL(path, baseUrl);
    const isHttps = url.protocol === 'https:';

    const options = {
      hostname: url.hostname,
      port: url.port || (isHttps ? 443 : 80),
      path: url.pathname + (url.search || ''),
      method,
      headers: {
        ...(body === undefined ? {} : { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(data) }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    };

    const req = (isHttps ? https : http).request(options, (res) => {
      if (res.statusCode === 401 && token && onUnauthorized) {
        try { onUnauthorized(); } catch {}
      }
      let buf = '';
      res.on('data', chunk => { buf += chunk; });
      res.on('end', () => {
        try { resolve(JSON.parse(buf)); } catch { resolve(buf); }
      });
    });

    req.on('error', reject);
    req.setTimeout(opts.timeoutMs || 10000, () => { req.destroy(new Error('Request timeout')); });  // uploads pass a longer time
    if (body !== undefined) req.write(data);
    req.end();
  });
}

/** A file download: resolves { status, headers, data } with the raw bytes. */
function getBinary(path, token, opts = {}) {
  return new Promise((resolve, reject) => {
    let baseUrl = config.BACKEND_URL;
    if (!baseUrl.startsWith('http')) baseUrl = 'https://' + baseUrl;
    const url = new URL(path, baseUrl);
    const isHttps = url.protocol === 'https:';
    const req = (isHttps ? https : http).request({
      hostname: url.hostname, port: url.port || (isHttps ? 443 : 80), path: url.pathname + (url.search || ''), method: 'GET',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    }, (res) => {
      if (res.statusCode === 401 && token && onUnauthorized) { try { onUnauthorized(); } catch {} }
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, data: Buffer.concat(chunks) }));
    });
    req.on('error', reject);
    req.setTimeout(opts.timeoutMs || 120000, () => { req.destroy(new Error('Request timeout')); });
    req.end();
  });
}

module.exports = { post, get, request, getBinary, setOnUnauthorized };
