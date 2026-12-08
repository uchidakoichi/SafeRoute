import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { meshCode, meshBbox, meshesAround } from '../../public/js/mesh.js';

const CASES = JSON.parse(readFileSync(new URL('../fixtures/mesh_cases.json', import.meta.url), 'utf8'));

test('fixture cases', () => {
  for (const [lat, lon, code] of CASES) assert.equal(meshCode(lat, lon), code, `${lat},${lon}`);
});

test('south edge exact', () => {
  assert.equal(meshCode(35 + 20 / 60, 139.5), '533904');
});

test('bbox size and round trip', () => {
  const [s, w, n, e] = meshBbox('533903');
  assert.ok(Math.abs(n - s - 5 / 60) < 1e-9);
  assert.ok(Math.abs(e - w - 7.5 / 60) < 1e-9);
  assert.equal(meshCode(s, w), '533903');
  for (const [, , code] of CASES) {
    const [s2, w2] = meshBbox(code);
    assert.equal(meshCode(s2, w2), code);
  }
});

test('meshesAround', () => {
  const lat = 35.3386, lon = 139.4875;
  assert.deepEqual(meshesAround(lat, lon, 1), ['533903']);
  const near = meshesAround(lat, lon, 20000);
  assert.ok(near.includes('533903'));
  assert.ok(near.includes('533904'));
  assert.equal(new Set(near).size, near.length);
  // east edge 139.5 is ~1.1 km away, south edge 35+20/60 is ~0.6 km away
  assert.deepEqual(meshesAround(lat, lon, 500), ['533903']);
  const r = meshesAround(lat, lon, 1500);
  assert.ok(r.includes('533904'));
  assert.ok(r.includes('523973'));
  assert.ok(!r.includes('533902'));
});
