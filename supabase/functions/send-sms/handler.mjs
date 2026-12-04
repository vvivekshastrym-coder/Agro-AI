// Supabase "Send SMS" hook: Supabase creates and checks the code, MSG91 only delivers it.
// Never log the code or the full phone number.

const MSG91_OTP_URL = 'https://control.msg91.com/api/v5/otp';
const MSG91_TIMEOUT_MS = 3500; // Supabase allows 5 seconds for the whole hook.

const json = (status, body) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const fail = (status, message) => json(status, { error: { http_code: status, message } });

export async function sendViaMsg91Sms({ mobile, otp }, env, fetchImpl) {
  const url = new URL(MSG91_OTP_URL);
  url.search = new URLSearchParams({
    template_id: env.MSG91_TEMPLATE_ID,
    mobile,
    otp,
    sender: env.MSG91_SENDER_ID || 'AGROAI',
  }).toString();
  const res = await fetchImpl(url.toString(), {
    method: 'POST',
    headers: { authkey: env.MSG91_AUTH_KEY, 'Content-Type': 'application/json' },
    body: JSON.stringify({ OTP: otp }),
    signal: AbortSignal.timeout(MSG91_TIMEOUT_MS),
  });
  const data = await res.json().catch(() => ({}));
  // HTTP 200 alone is not success: MSG91 reports failures in the body.
  return res.status === 200 && data.type === 'success';
}

/** verify(rawBody, headers) must throw unless the request carries a valid Supabase signature. */
export async function handleSendSms(req, { verify, env, fetchImpl = fetch, log = console.warn }) {
  if (req.method !== 'POST') return fail(405, 'Method not allowed');
  const raw = await req.text();
  let event;
  try {
    event = verify(raw, Object.fromEntries(req.headers));
  } catch {
    return fail(401, 'Invalid signature');
  }
  if (!env.MSG91_AUTH_KEY || !env.MSG91_TEMPLATE_ID) return fail(500, 'SMS delivery is not configured');

  const digits = String(event?.user?.phone ?? '').replace(/\D/g, '');
  const otp = String(event?.sms?.otp ?? '');
  if (!/^91[6-9]\d{9}$/.test(digits) || !/^\d{6}$/.test(otp)) return fail(422, 'Unsupported phone number or code');

  try {
    if (await sendViaMsg91Sms({ mobile: digits, otp }, env, fetchImpl)) return json(200, {});
    log(`send-sms: MSG91 rejected delivery for number ending ${digits.slice(-4)}`);
  } catch (err) {
    log(`send-sms: MSG91 unreachable (${err?.name ?? 'Error'})`);
  }
  return fail(502, 'Could not send the code. Please try again.');
}
