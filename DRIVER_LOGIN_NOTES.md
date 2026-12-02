# Driver login notes

## Existing flow inspected

- The login screen is the auth welcome view in `index.html`. `setRole`, `completeLogin`, Firebase OTP verification, backend phone OTP verification, and the `agro:signed-in` callback are the existing sign-in paths.
- `sessionStorage` preserves the Farmer/Driver intent and the requested Logistics return path across refreshes and Google OAuth. The intent only selects the destination; it does not authorize driver features.
- The web driver registration wizard and application status page are `/logistics/register/driver` and `/logistics/application`, backed by `js/driver/driver-app.js` and `/api/drivers`.
- `GET /api/drivers/me/next` chooses the next route from the caller's stored `driver_profiles.status`: no profile or draft returns the wizard; submitted, under review, needs-info, approved, rejected, or suspended returns the status page.
- After driver sign-in, the client follows that endpoint's route and discards any saved page link; a stale-session `401` returns to Driver sign-in rather than farmer onboarding. The login intent still never authorizes access.
- Driver web OTP send and resend use the FastAPI endpoint only so Firebase fallback cannot bypass its per-phone cooldown or per-IP limit. Farmer OTP keeps the existing Firebase fallback.
- Driver API writes require a signed-in, non-guest `User`; each profile is scoped by `user_id`. `users.phone` and `users.email` are unique. The approval action in `backend/app/routers/admin_drivers.py` grants the `driver` `UserRoleGrant`; the login toggle never writes that grant. SQL `has_role(uid, role)` reads `user_roles`, whose client policies do not permit role writes.
- Driver application data is in `driver_profiles`, `driver_vehicles`, `driver_kyc_documents`, `driver_bank_details`, service-area/goods tables and notifications, defined in `backend/app/database/models.py` and migration `supabase/migrations/0011_driver_network.sql`. The transport-company portal is separate.

## Reused and added

- Reused the existing auth UI, Google and OTP flows, server-issued token, driver API, Logistics routes, theme and translations. Added a Driver language picker for English, Kannada and Hindi and a public pre-registration documents checklist at `/driver-documents`.
- `driver-documents.html` reflects the document requirements in `driver_network.required_doc_slots` and the current driver wizard. It warns drivers not to submit full Aadhaar or bank account numbers.
- Driver status notifications are in-app only today. `backend/app/services/driver_network.py` explicitly notes there is no SMS/WhatsApp provider wired for status messages. Add delivery only after a provider and approved message templates are configured; then keep in-app notices as the source of truth and report delivery failures without blocking status changes.

## Review before launch

- Kannada copy in the existing app is marked as a draft requiring native-speaker review. The new checklist Kannada and Hindi translations also need language review.
- Review the neutral Driver Partner terms placeholder before it is treated as legal terms.
- Confirm SMS provider delivery, resend limits and costs in production. Driver status WhatsApp delivery remains pending provider configuration.
