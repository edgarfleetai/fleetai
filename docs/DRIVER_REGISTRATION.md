# Рабочая регистрация водителей — staged, not enabled on Render

## Условия Эдгара (01.01.2027)

- Приглашение на выбранную свободную машину, анкета: ФИО, основной телефон,
  запасной телефон только при необходимости и согласии его владельца.
- **Не загружаем и не сохраняем фотографии паспортов, прав и других документов.**
  Оригиналы проверяются при выдаче. В анкете нет полей паспортных/водительских
  номеров, нет загрузки файлов и нет автоматического подтверждения личности.
- Владелец отмечает реальную проверку оригиналов и основного номера, отдельно
  оформляет и проверяет подписанный договор, назначает водителя и оформляет акт
  передачи. Только после этого заявка открывает действующий кабинет. Никаких
  начислений, изменения баланса, назначения/выдачи или платежей из заявки.
- Условия проекта договора: один допущенный водитель; Набережные Челны плюс
  100 км от официальной границы (за пределами — письменное разрешение);
  неустойки: передача руля третьему лицу 15 000 ₽, выезд без согласования
  5 000 ₽, намеренное отключение GPS 10 000 ₽, сокрытие ДТП 10 000 ₽.
  Подтверждённый ущерб рассматривается отдельно, с учётом страховых выплат;
  суммы и формулировки должны пройти юридическую проверку. При отрицательном
  подтверждённом балансе уведомление и 2 часа на пополнение; только потом
  возможное ограничение **следующего запуска** безопасно, на припаркованном
  авто с заглушённым двигателем. Это условие договора, не функция блокировки.

## Release prerequisites

Production dashboard is currently Render in Oregon; existing Postgres is
documented as Neon. Under Art. 18(5) of Federal Law 152-FZ, including amendments
effective 01.07.2025, data collection/storage for Russian citizens generally
must use Russian-located databases. Even names/phone numbers are personal data.
Do not enable registration here or send real applicant details to any foreign
database. Move/verify both the registering backend and storage in Russia;
review existing contract processing, retention, access, cross-border transfers,
operator privacy notice, security measures and applicable notification
requirements with a Russian privacy/legal specialist. Do not copy or delete
production data without an approved migration/retention plan. A provider's
infrastructure certification is not by itself operator compliance.

The new application part is off by default. To enable AFTER those prerequisites
and owner authorization set explicit Russia attestation
`DASHBOARD_REGISTRATION_READY=1` and `DASHBOARD_REGISTRATION_DATA_REGION=RU`,
and supply actual approved `DASHBOARD_REGISTRATION_NOTICE_VERSION` and
`DASHBOARD_REGISTRATION_NOTICE_TEXT`. Do not set these on the current foreign
service. Configuration only enables a module after validation; it cannot
establish geographical residency by itself.

The existing contract workflow must be adapted to a legally reviewed version
of the agreed terms. Keep necessary signed documents in the lawful separate
contract repository. The contact registration does not generate, save, email
or sign a contract or upload identity documents. The owner uses the separate
contract process and manually verifies actual handover. This is intentionally
not a shortcut that generates a contract or signs it without identity evidence.

## Access and persistence

- Owner-only routes issue an expiring one-time invite link for a free car;
  the fragment token is never logged in the URL or stored unhashed.
- Driver claim uses a separate secure HttpOnly cookie; all writes are
  origin/CSRF checked. Candidate cannot inspect another applicant.
- Draft/active invitation expires in 48h; applicant session expires in 7d.
  Hourly housekeeping purges expired applications; rejection and handoff erase
  contact fields immediately. No scans, biometric information, passport/rights
  fields or payment data. No analytics, external font assets or phone messages
  from registration. Owner confirms original documents and phone in person.
- Cabinet handoff requires same applicant name + phone + car in a signed
  contract with PDF hash, manual handover and actual matching existing vehicle
  assignment. Auth is revalidated under lock and a standard one-use driver
  ticket is issued once. Application process never writes the rental ledger.

## Verification

Run the focused Python tests and JS syntax checks on a synthetic test database.
Test invite, rejected cross-origin writes, missing/wrong signatures, same-car
and identity checks, identity-field allowlist, stored contact erasure, expiry
purge and actual cabinet login. Then perform a separate owner-approved staged
rollout on the verified Russian service, not on current Render.

## Current one-link, single-code driver app (2027-01-02)

The published route is `/contract-local`, with local-only document recognition
and PDF formation, shared free-car catalog, one owner-confirmed contract code,
seven photos, driver confirmation of the photo checklist, and access to the
existing driver cabinet. The old persistent contact-registration route remains
disabled and is not required for this app.

The real-mode implementation now accepts the actual owner's explicit assignment
authorization when issuing the one-time contract code; a service identifier
can be generated without typing a passport, phone, or full name on the server.
The app executes the same existing locked assignment and work-status operations
in a single transaction **only after the driver confirms the vehicle photos**,
starts with zero only if the previous balance and deposit are zero, preserves
both stored rates, and issues a current-assignment-scoped driver ticket. No
bank credentials, payment handling, rent formulas or existing assignments are
changed. A changed assignment/epoch, nonzero residual wallet/deposit, changed
tariff, foreign downtime or inconsistent status blocks the handoff. Retry of
the same digest does not create another assignment or opening balance. A
photo checklist receipt proves exactly what the driver confirmed; it is not a
second owner signature. Existing owner-issued cabinet links remain supported.

### Activation checklist (NOT enabled on current foreign production)

- Confirm the actual storage jurisdiction and documented lawful handling of
  identity, operational driver IDs, vehicle photoacts and signed documents.
  Passport scans and raw identity fields remain entirely on the driver's
  device. Signed PDF copies are retained separately in a verified lawful
  repository/local device. A random service identifier minimizes exposure but
  is not automatically anonymization if an operator can link it to a person.
- Verify the agreed simple-electronic-signature rules and the complete final
  contract/lessor/vehicle details against applicable Russian requirements.
  Current project contract is a draft; a server digest/code receipt alone
  does not establish that the legal rules were approved.
- Keep the existing foreign Render deployment in preview until these checks
  are resolved; no configuration flag can turn a foreign database into a
  Russia-located database. Do not falsely set the geographic attestation.
- On the verified compliant deployment only, owner authorizes real operation,
  configure `DASHBOARD_LOCAL_SIGNING_READY=1`,
  `DASHBOARD_LOCAL_SIGNING_REGION=RU`,
  `DASHBOARD_LOCAL_SIGNING_RULES_APPROVED=1`,
  `DASHBOARD_LOCAL_SIGNING_SINGLE_WORKER=1`; retain the existing
  bank integration and deployment write protections. Actual owner code issuance
  from the free-car catalog requires explicit authorization of assignment and
  commencement of the existing rent schedule. Never run real assignment tests
  against production: use `scripts/check_local_real_registration_browser.py`.
- With the owner present, pilot an actual free car only after verifying the
  signed-copy handling, data arrangement, zero prior balance/deposit and the
  live payment readiness. Do not initiate a bank payment as an automated test.

## ID-only operational release (owner approved, 2027-01-02)

This is a distinct, explicitly authorized **live operational** mode; the
previous Russia/legal-signing attestation is not changed. Enable only
`DASHBOARD_LOCAL_OPERATIONAL_READY=1` together with the verified single-worker
configuration. Do not set `DASHBOARD_LOCAL_SIGNING_REGION=RU` on Render.

- The driver still processes passport, name, address and phone locally on the
  device and exports the contract and photo report. No raw image, document, name,
  phone or address is accepted by the onboarding server. The owner authorization
  can only create an automatically generated opaque service ID for the new
  driver. Any proposed name supplied by the owner client is rejected in this
  mode. An existing assigned driver cannot be enrolled through this flow:
  use the existing driver cabinet workflow instead.
- The owner confirms the exact contract digest and explicitly authorizes
  assignment under the existing financial rules after actual photo inspection.
  The code is an operational agreement/version confirmation, NOT an attestation
  of the legal validity of an electronic signature. The displayed receipt and
  rule namespace are distinct from preview and verified legal-signing evidence.
  Both local copies must be saved before navigating away; no extra owner code.
- The service ID can still be linkable to a person by the operator. This
  reduces information disclosure; it is not a categorical guarantee of
  anonymization or compliance with 152-FZ. The owner should verify the privacy
  and simple electronic signature arrangements separately. The existing
  bank/cabinet/financial data infrastructure is unchanged; no region claim
  is made, and no new passport database is created.
- Re-test the operational path with synthetic data using
  `CHECK_OPERATIONAL_ID_ONLY=1 scripts/check_local_real_registration_browser.py`.
  Live release checks must not reserve a real vehicle, create an assignment,
  or send a bank payment. Real issuance is solely triggered by the owner's
  personal approval of the applicant's exact contract and the driver's
  confirmation of photo inspection.
