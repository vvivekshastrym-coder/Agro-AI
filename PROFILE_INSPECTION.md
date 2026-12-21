# Profile inspection (Step 0)

Date: 2026-12-12. Inspected on branch `feature/build-now`, including its uncommitted UI restyle.
Nothing was changed by this inspection except adding this file. No tests were run for it.

## 1. Headline findings

1. **A farmer profile lives in four places that do not sync.**

   | Who / where | Stored in | Contents |
   |---|---|---|
   | App, Google (Supabase) sign-in | Supabase `farmer_profiles`, `farmer_farms`, `farmer_farm_crops` (0016), written directly by the app | name, language, state, district, taluk, village; farms; crops |
   | App, OTP sign-in | backend `farmer_app_profiles` (farms and crops as JSON) | same shape |
   | Website | browser `localStorage` (`agroAiProfile`), partly filled from `users` | name, state, village, land, crop, language |
   | Backend farm records | SQL `farms`, `farm_crops` (`/api/agri/farms`) | separate, richer shape |

   So Scenario A (same farmer profile on website and app) fails today.

2. **Agro GPT does not see the farm profile entered in the app.** It reads `users`, `farms` and `farm_crops`; the app writes to the other two stores. The Agro GPT screen says it reads your farm's crop and history, which is not true for app-entered data.
3. **Account deletion leaves profile data behind.** `DELETE /api/auth/me` does not delete `farmer_app_profiles` or the Supabase profile tables.
4. **Approval is wider than the Super Admin only.** Driver approval allows super_admin, admin and supervisor. Seller approval also allows seller_reviewer.
5. **The live Supabase database could not be inspected.** The project the app uses is not in the connected Supabase account (that account shows two other projects, both inactive). Which migrations are applied in production is UNVERIFIED.

## 2. What exists

| Area | Exists | Gap |
|---|---|---|
| Sign-in | Google, mobile/email OTP, guest. Website and app call the same backend. | Account linking not tested. |
| App farmer screens | `Onboarding.tsx` (5 steps, saves drafts), `FarmerProfile.tsx`, completion percentage | No soil, water detail, practices, history, preferences beyond alerts, plots, variety, growth stage |
| Website farmer setup | One short form | Saves in the browser only, as far as the code read shows |
| Soil | `/api/agri/soil/report` truthfully returns "unavailable" | No tables, no lab report upload |
| Roles | `user_roles` + `has_role` (0011, 0013): farmer, driver, transport_company, admin, support | No seller or drone values. Seller status is in `mart_sellers`; drone roles in `drone_role_assignments`. No single "my roles" endpoint |
| Driver registration | Website wizard (`drive.html`, `/api/drivers/me/*`): draft, submitted, under_review, needs_info, approved, rejected, suspended; documents, consent, notifications | Not in the app. The app's driver screen is for trips only |
| Transport company | `logistics.html`, `/api/company-partners/*` | Not in the app |
| Seller | Mart tables, app `MartSeller.tsx`, admin console | Production state unverified |
| Drone | Drone tables, `/api/drone/applications`, documents | Out of this task's build scope |
| Admin | `DriverApplications`, `LogisticsDriverManagement`, `MartConsole`, `DroneOperations`, `AuditLogs`, signed document links | No single list of all applications |
| Live site | `/logistics` returns 200; `/api/drivers/config` 200; `/api/farmer-profile` asks for sign-in (401) | Signed-in flows not tested |

The Android app is one React codebase (`agro-ai-app`). The Play build is the Flutter shell that bundles it (decision of 8 Dec), so React changes reach the app after the bundle is rebuilt.

## 3. Proposed changes (nothing built yet)

**Phase 1: one farmer profile**
- Make the backend API the only way to read and write farmer profiles, for both sign-in types and both platforms. Reuse `farms` and `farm_crops` so Agro GPT sees the data; keep `farmer_app_profiles` for personal details.
- Add only missing columns and tables: soil profile, soil reports, farm history, preferences.
- Copy existing Supabase and `farmer_app_profiles` farm data into the new shape. Additive only, old tables kept, with rollback. **This is the main migration risk:** duplicate farms for someone who used both sign-in types, and unit or ownership value mismatches.
- Extend account deletion to cover every profile store.

**Phase 2: screens**
- Extend the existing app onboarding and profile screens with the missing steps, save-and-continue-later, and soil labels.
- Website: replace the browser-only farmer form with the same steps, saving to the API.

**Phase 3: roles and driver**
- One "my roles and application status" endpoint built from existing tables.
- Role switcher in the account menu (Approved roles only).
- Driver and transport company registration in the app, using the existing endpoints and fields.

**Phase 4: approvals and admin**
- Super Admin only for approve, reject, suspend and reinstate; others submit a recommendation.
- One applications list in the admin console.

## 4. Conflicts between the two prompts

The second prompt was treated as winning (more specific, marked as owner decisions).

| Topic | First prompt | Second prompt |
|---|---|---|
| Welcome and sign-in screens | Redesign with Get Started and role cards | UI freeze |
| Seller and drone dashboards | Build them | Do not build; Coming soon or application only |
| App technology | Flutter | React + Capacitor |
| Who approves | Authorised administrators | Super Admin only |

`AgroAI_Master_Features_Production_Prompt.md` was not found in the repo or Downloads, so sections C12 and Part 10 (X2), which the second prompt refers to, have not been checked.

## 5. Questions, with recommended answers

| # | Question | Recommendation |
|---|---|---|
| 1 | Source of truth for profile, farm, crop? | Existing app screens; backend API with `farms` and `farm_crops` |
| 2 | Role selection after sign-in? | No new step. Keep the current choice screen; applications start from More and the account menu |
| 3 | Required at first sign-in? | Full name and language only |
| 4 | Crop and growth-stage lists? | The app's current crop list; growth stages supplied or approved by you, not invented |
| 5 | Soil lab report upload at launch? | Yes, private storage, shown as "uploaded"; "Verified from a lab report" per the second prompt's rule |

## 6. Before building

- Commit the current UI restyle and Agro GPT work first, then create `feature/farmer-profile` from it, so the two sets of changes stay separate.
- UI-freeze baseline: the restyled app as it is now. Before-screenshots of every screen will be taken before the first edit.
