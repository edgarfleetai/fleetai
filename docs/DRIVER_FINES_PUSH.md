# Driver fines and Web Push (dashboard v4)

The existing dashboard cabinet at `/d` receives **separate** fine records; nothing in this feature changes a wallet, rent balance, expense, or bank payment. A driver's statement that they paid is not confirmation from the authority.

## Owner workflow

1. Open **Штрафы** in the dispatcher. Add a notice using its full plate; the intake integration can also create a draft.
2. Open the official fine record. Enter UIN, exact amount (including kopecks), violation date/time in Moscow time, deadline, and reason.
3. Verify rental/hand-over records for the **actual violation time**. The cabinet only supports a verified current assignment. Do not publish if the driver was different or the identity is uncertain.
4. Publish; the fine is visible only to the same verified driver and assignment epoch. Assigning a different driver does not transfer old fines.
5. The driver can report payment. This pauses reminders while awaiting review, but does not mark the fine paid. Confirm payment/cancellation from authoritative evidence; reopen if unpaid. Historical records remain visible to the same assignment.

## Intake from Gmail

The sender must provide a trustworthy notification ID, normalized/full plate, and optionally the date of the email (which is NOT the violation time). The isolated integration creates only draft rows and deduplicates by source ID. Publication also requires a unique official UIN. An account login or raw personal email content is never forwarded to drivers.

The dedicated integration is disabled unless `DASHBOARD_FINE_INTAKE_TOKEN` is set to a unique random secret of at least 32 characters. Do not reuse owner, cron, bank, Hermes, or Telegram credentials. Make a POST to `/api/integrations/fines/v1/intake`, using Authorization Bearer with that secret, and JSON shaped like:

```json
{"source_id":"gmail:example-notice-id","plate":"А123ВС716","notice_date":"2026-12-31"}
```

The token cannot read records, publish, clear payment status or change a wallet. Configure the mail automation with the secret through a suitable secure credential store only; never paste it into chat or put it in a repository. If the official notice only has a plate, leave details blank until verified in the official account. Existing mail monitoring is independent until this connection is configured.

## Push

Configure dashboard-only environment variables:
- `DASHBOARD_PUSH_PUBLIC_KEY`: base64url uncompressed P-256 public key.
- `DASHBOARD_PUSH_PRIVATE_KEY`: matching VAPID private key in base64url DER format supported by pywebpush.
- `DASHBOARD_PUSH_SUBJECT`: working operator contact, `mailto:...` or HTTPS URL.

Generate the VAPID pair outside the repository in a secure environment. Keep the private key in the server secret store. The public key is deliberately exposed only to authenticated drivers enabling push. Never rotate it casually: previously enrolled devices may have to subscribe again.

Drivers open the cabinet as a home-screen web app on supported phones and tap **Включить уведомления**. iPhone users must install/open the web app from Home Screen; if an older shortcut does not support Web Push, recreate it. The permission prompt is voluntary. Notification text is generic; no UIN, amounts, driver names or plates are sent to locked screens. Service worker is push-only and never caches financial responses.

While the dashboard is running, its existing background loop checks about every 5 minutes. An opted-in active device receives one notification for new open fines and at most one routine reminder per Moscow day after 09:00. Paid, cancelled and reported fines are excluded. Revoked or reassigned sessions cannot receive new notices. If the hosting plan suspends the dashboard, reminders wait until it resumes; use a separately authorized always-running schedule for strict delivery. A provider accepting the push does not guarantee phone delivery.

Verify on staging first, with synthetic fixtures and mocked push delivery. For real-device testing after an authorized release, use a separately enrolled test driver and test fine. Confirm receipt, disable permission, switch assignments and confirm no further reminders. No deployment, production database access, fine publication or external driver contact is performed by these tests.
