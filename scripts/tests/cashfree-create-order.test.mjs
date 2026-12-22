import test from "node:test";
import assert from "node:assert/strict";
import handler, { createCashfreeOrder } from "../../api/cashfree/create-order.js";

function makeRes() {
  const headers = {};
  return {
    statusCode: 200,
    headers,
    body: "",
    setHeader(k, v) {
      headers[k.toLowerCase()] = v;
    },
    end(chunk = "") {
      this.body += chunk;
    },
    json() {
      return JSON.parse(this.body);
    },
  };
}

test("rejects non-POST methods with 405", async () => {
  const res = makeRes();
  await handler({ method: "GET", headers: {} }, res);
  assert.equal(res.statusCode, 405);
  assert.equal(res.json().error.code, "METHOD_NOT_ALLOWED");
});

test("returns 503 when Cashfree credentials are missing", async () => {
  const prevId = process.env.CASHFREE_APP_ID;
  const prevSec = process.env.CASHFREE_SECRET_KEY;
  delete process.env.CASHFREE_APP_ID;
  delete process.env.CASHFREE_SECRET_KEY;
  try {
    const res = makeRes();
    await handler({ method: "POST", headers: {}, body: {} }, res);
    assert.equal(res.statusCode, 503);
    assert.equal(res.json().error.code, "PAYMENT_PROVIDER_NOT_CONFIGURED");
  } finally {
    if (prevId !== undefined) process.env.CASHFREE_APP_ID = prevId;
    if (prevSec !== undefined) process.env.CASHFREE_SECRET_KEY = prevSec;
  }
});

test("validates order details and returns 400 on invalid input", async () => {
  process.env.CASHFREE_APP_ID = "test_app_id";
  process.env.CASHFREE_SECRET_KEY = "test_secret_key";
  process.env.CASHFREE_ENV = "sandbox";

  const res = makeRes();
  await handler(
    {
      method: "POST",
      headers: { origin: "https://www.agroai.live" },
      body: { order_amount: -10, customer_details: { customer_id: "u1", customer_phone: "123" } },
    },
    res,
  );
  assert.equal(res.statusCode, 400);
  assert.equal(res.json().error.code, "INVALID_ORDER");
  assert.equal(res.headers["access-control-allow-origin"], "https://www.agroai.live");
});

test("createCashfreeOrder authenticates with headers and returns payment_session_id", async () => {
  let capturedUrl = "";
  let capturedHeaders = {};
  let capturedBody = null;

  const mockFetch = async (url, opts) => {
    capturedUrl = url;
    capturedHeaders = opts.headers;
    capturedBody = JSON.parse(opts.body);
    return {
      ok: true,
      status: 200,
      async json() {
        return {
          order_id: capturedBody.order_id,
          cf_order_id: "cf_12345",
          order_amount: 499,
          order_currency: "INR",
          order_status: "ACTIVE",
          payment_session_id: "session_abc123",
        };
      },
    };
  };

  const result = await createCashfreeOrder(
    {
      order_id: "agro_plan_001",
      order_amount: 499,
      order_currency: "INR",
      customer_details: { customer_id: "farmer_42", customer_phone: "9876543210" },
    },
    {
      appId: "app_id_xyz",
      secretKey: "secret_xyz",
      environment: "production",
      apiVersion: "2025-01-01",
      baseUrl: "https://api.cashfree.com/pg",
    },
    mockFetch,
  );

  assert.equal(capturedUrl, "https://api.cashfree.com/pg/orders");
  assert.equal(capturedHeaders["x-client-id"], "app_id_xyz");
  assert.equal(capturedHeaders["x-client-secret"], "secret_xyz");
  assert.equal(capturedHeaders["x-api-version"], "2025-01-01");
  assert.equal(result.ok, true);
  assert.equal(result.payment_session_id, "session_abc123");
  assert.equal(result.environment, "production");
  assert.equal(JSON.stringify(result).includes("secret_xyz"), false);
});

test("createCashfreeOrder maps auth failures and never leaks secret", async () => {
  const mockFetch = async () => ({
    ok: false,
    status: 401,
    async json() {
      return { message: "authentication Failed" };
    },
  });

  await assert.rejects(
    () =>
      createCashfreeOrder(
        { order_id: "o1", order_amount: 100, order_currency: "INR", customer_details: {} },
        {
          appId: "app_id_xyz",
          secretKey: "super_secret_value",
          environment: "production",
          apiVersion: "2025-01-01",
          baseUrl: "https://api.cashfree.com/pg",
        },
        mockFetch,
      ),
    (err) => {
      assert.equal(err.code, "PAYMENT_PROVIDER_AUTH_ERROR");
      assert.equal(err.message.includes("super_secret_value"), false);
      return true;
    },
  );
});
