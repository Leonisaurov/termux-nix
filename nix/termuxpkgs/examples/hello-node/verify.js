'use strict';

// Verificación offline de procedencia: el tarball vendorizado de ms debe
// coincidir con la integridad fijada en package-lock.json. Sin red.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const root = __dirname;
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
const lock = JSON.parse(fs.readFileSync(path.join(root, 'package-lock.json'), 'utf8'));
const dep = pkg.dependencies.ms;
const entry = lock.packages && lock.packages['node_modules/ms'];
if (!entry || entry.version !== dep) {
  throw new Error('package-lock.json no fija ms ' + dep);
}
const tgz = fs.readFileSync(path.join(root, 'vendor', `ms-${dep}.tgz`));
const integrity = 'sha512-' + crypto.createHash('sha512').update(tgz).digest('base64');
if (integrity !== entry.integrity) {
  throw new Error(`integridad no coincide: ${integrity} != ${entry.integrity}`);
}
console.log(`termuxpkgs-node-lock-ok ms=${dep} integrity=${integrity}`);
