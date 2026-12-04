import { Webhook } from 'npm:standardwebhooks@1.0.0';
import { handleSendSms } from './handler.mjs';

Deno.serve((req) =>
  handleSendSms(req, {
    verify: (raw: string, headers: Record<string, string>) => {
      const secret = (Deno.env.get('SEND_SMS_HOOK_SECRET') ?? '').replace('v1,whsec_', '');
      return new Webhook(secret).verify(raw, headers);
    },
    env: Deno.env.toObject(),
  })
);
