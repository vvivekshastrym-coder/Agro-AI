import { test } from 'node:test';
import assert from 'node:assert/strict';
import { handleSendSms } from './handler.mjs';

const env = { MSG91_AUTH_KEY: 'auth-secret', MSG91_TEMPLATE_ID: 'tpl1' };
const event = { user: { phone: '919876543210' }, sms: { otp: '123456' } };
const request = (body = event) => new Request('https://x/send-sms', { method: 'POST', body: JSON.stringify(body) });
const accept = (raw) => JSON.parse(raw);
const msg91 = (status, body, calls = []) => async (url, init) => {
  calls.push({ url, init });
  return new Response(JSON.stringify(body), { status });
};

test('delivers the Supabase code through MSG91', async () => {
  const calls = [];
  const res = await handleSendSms(request(), { verify: accept, env, fetchImpl: msg91(200, { type: 'success' }, calls) });
  assert.equal(res.status, 200);
  const url = new URL(calls[0].url);
  assert.equal(url.searchParams.get('mobile'), '919876543210');
  assert.equal(url.searchParams.get('otp'), '123456');
  assert.equal(calls[0].init.headers.authkey, 'auth-secret');
});

test('a bad signature sends nothing', async () => {
  const calls = [];
  const res = await handleSendSms(request(), { verify: () => { throw new Error('bad'); }, env, fetchImpl: msg91(200, { type: 'success' }, calls) });
  assert.equal(res.status, 401);
  assert.equal(calls.length, 0);
});

test('HTTP 200 with an MSG91 error is a failure, and the code is never logged', async () => {
  const logs = [];
  const res = await handleSendSms(request(), { verify: accept, env, fetchImpl: msg91(200, { type: 'error' }), log: (m) => logs.push(m) });
  assert.equal(res.status, 502);
  assert.equal(res.headers.get('content-type'), 'application/json');
  assert.ok(!logs.join(' ').includes('123456') && !logs.join(' ').includes('9876543210'));
});

test('network failure is reported', async () => {
  const res = await handleSendSms(request(), { verify: accept, env, fetchImpl: async () => { throw new TypeError('down'); }, log: () => {} });
  assert.equal(res.status, 502);
});

test('non-Indian numbers and missing settings send nothing', async () => {
  const calls = [];
  const fetchImpl = msg91(200, { type: 'success' }, calls);
  const foreign = await handleSendSms(request({ user: { phone: '14155550100' }, sms: { otp: '123456' } }), { verify: accept, env, fetchImpl });
  const unset = await handleSendSms(request(), { verify: accept, env: {}, fetchImpl });
  assert.equal(foreign.status, 422);
  assert.equal(unset.status, 500);
  assert.equal(calls.length, 0);
});
