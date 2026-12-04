const assert = require('node:assert/strict');
const test = require('node:test');
require('../../js/engine/singleflight.js');
const { singleFlight } = globalThis.AgroRequestSingleFlight;

test('concurrent guest-token requests share one backend request', async () => {
  let calls = 0;
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const getToken = singleFlight(async () => {
    calls += 1;
    await gate;
    return 'guest-token';
  });

  const first = getToken();
  const second = getToken();
  assert.strictEqual(first, second);
  release();
  assert.deepEqual(await Promise.all([first, second]), ['guest-token', 'guest-token']);
  assert.equal(calls, 1);
});

test('a failed request releases the flight so the next call can retry', async () => {
  let calls = 0;
  const getToken = singleFlight(async () => {
    calls += 1;
    if (calls === 1) throw new Error('temporary failure');
    return 'guest-token';
  });

  await assert.rejects(getToken(), /temporary failure/);
  assert.equal(await getToken(), 'guest-token');
  assert.equal(calls, 2);
});
