'use strict';

const ms = require('ms');
const pkg = require('./package.json');
const lock = require('./package-lock.json');

function main() {
  if (pkg.dependencies.ms !== lock.packages['node_modules/ms'].version) {
    throw new Error('package.json y package-lock.json no coinciden para ms');
  }
  if (ms('2 minutes') !== 120000) {
    throw new Error('dependencia ms no devuelve el resultado esperado');
  }
  console.log('termuxpkgs-node-ok ms=' + ms(60000));
}

main();
