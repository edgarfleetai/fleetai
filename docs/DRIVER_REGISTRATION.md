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
