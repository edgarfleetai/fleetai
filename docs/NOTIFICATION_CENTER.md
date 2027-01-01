# FleetAI notification center

Three staged rule groups use the same dispatcher data. Alerts do not change balances, debts, repairs, vehicle status, payments, investor settlements or GPS configuration.

1. **Rent:** owner sees current recorded wallet coverage, zero/negative balance and separately overdue contractual period. Neither debt is added to the other. A paused or unassigned car is excluded, and stale daily accrual is flagged for review instead of generating payment pressure. Drivers can receive 2-day, 1-day and zero/negative balance warnings; on zero/negative balance, one routine reminder per Moscow day after 09:00. New credited positive wallet transactions can produce a generic receipt notification after subscription baseline.
2. **Repairs:** oil warnings use the existing interval (15,000 km, warning at 1,000 km remaining) and recorded mileage source. Unplanned repair/downtime lasting 2 days, missed planned repair date and short-interval repeat part replacements are surfaced. Rent × downtime days is explicitly estimated opportunity, not a financial entry. The driver's own recorded oil status can prompt a maintenance reminder.
3. **Fleet:** ready cars without drivers, verified stale GPS timestamps on working cars, owner-entered document expiries within 14 days, and investor period ends within 2 days. Unknown GPS data, prior preparation, retired/personal vehicles and uncertain records must not produce false per-car conclusions.

The owner sees the center at `/#alerts`, can set repair/document deadlines and separately toggle owner groups and driver message categories. These are reminders, not replacement repairs or finance records. Deadlines require actual dates from documents/repair plans; missing dates are not inferred. A push on a locked phone contains no plate, amount, personal data or investor information.

Driver enrollment: existing fine-only subscriptions remain valid for fines. For additional messages, drivers open the updated cabinet and press **Включить уведомления (аренда, штрафы, ТО)**. The browser confirms it has the v2 worker before the server allows new categories. Push delivery state is separate from rental records, tied to the current session and driver assignment; stale sessions cannot receive new messages. Push provider acceptance is not a guaranteed device delivery. The free hosting service must be awake for background delivery; the existing scheduled wake can wake it.

## Owner digest integration

Configure a dedicated random `DASHBOARD_ALERTS_READ_TOKEN` of at least 32 characters in the dashboard secret store. Never reuse a driver, fine intake, cron, owner, or bank credential. Only `GET /api/integrations/alerts/v1/summary` accepts this token. It returns an action-only summary with source freshness indicators, and cannot read raw financial transactions, documents, accounts, or mutate settings/balances. Configure the Dot's securely stored credential to request this endpoint. Send a concise owner digest once each morning; out-of-cycle checks should report only newly critical problems and avoid duplicates. Never label stale/source-unavailable balances or GPS readings as confirmed facts.

Storage is initialized through the existing dedicated write engine; the reporting engine remains read-only. Initialization failure disables only the notification center, not the dispatcher, fines or rental workflows. On release test authorization, new device subscription, delivery and revocation on a real phone; do not generate fake fine/balance entries in production.

## Owner phone notifications

The owner can install FleetAI as a Home Screen web app (owner manifest ID `/`,
distinct from the driver's `/d`), sign in, and open **Уведомления → Уведомления
на телефон → Включить на телефоне**. Permission must be given on that device.
**Отправить тест** sends a generic test to that device; acceptance by the push
service is not proof of actual delivery until the phone shows it. The owner
worker has no fetch/cache handler. It routes the tap to authenticated alerts
or fines. On iOS 16.4+ use the Home Screen web app, not an ordinary Safari tab.

Opt-in is stored in an independent owner subscription table, validated against
the owner account password fingerprint before sending, not against an 8-hour
browser session. On a device's explicit logout, revoke that device; a
different device remains opted in. The owner can disable one or all devices.
No vehicle, debt, driver, plate, amount, or investor details are sent to the
lock screen. The warm loop sends one brief morning reminder (not before 09:00
Moscow) and material new critical or newly imported fine alerts, with persistent
deduplication and bounded delivery attempts. The free host may be asleep:
an authorized scheduled health request wakes it before the morning and during
the day; delivery may be delayed during startup. No chat summaries are needed
once owner phone delivery is confirmed. No new financial mutation is introduced.
