# Keycloak `sub` claim fix

## Root cause

The `byoc-dashboard` client in the local `byoc-local` realm did not have Keycloak's built-in `basic` client scope assigned as a default scope. In Keycloak 25+, the `sub` access-token claim is supplied by the `Subject (sub)` protocol mapper in the `basic` scope. The backend correctly requires `sub`; do not weaken JWT validation.

## Apply to the existing local realm (preserves users and data)

From the repository root, in the same shell:

```bash
set -a
source .env
set +a
python3 scripts/fix-keycloak-subject-scope.py
```

The script obtains a local Keycloak admin token in memory, locates the existing `basic` scope and `byoc-dashboard` client, adds the scope if missing, and verifies the assignment. It is safe to run more than once. It does not delete or recreate the realm, users, organizations, PostgreSQL data or Keycloak volume.

If the admin API rejects the local admin credentials, use the Keycloak Admin Console instead:

1. Open `http://localhost:8088` and sign into the **master** realm with the local bootstrap admin.
2. Switch to realm `byoc-local`.
3. Open **Clients → byoc-dashboard → Client scopes**.
4. Click **Add client scope**, select `basic`, and assign it as **Default** (not Optional).
5. Save.

## Refresh the browser session

Sign out of the BYOC dashboard completely and sign in again. Existing access tokens do not gain new claims retroactively.

Restarting Keycloak is not required after changing the client scope through the Admin API/Console. If you also updated the realm import JSON, the change affects clean realm imports; the existing realm must still be updated with the script or Admin Console because Compose imports use `IGNORE_EXISTING` for an already-created realm.

## Verify

Run:

```bash
docker compose logs --since=3m organization-service | grep -Ei 'missing_required_claim|401 Unauthorized'
```

Then open the workspace page. The `missing_required_claim claim=sub` error should disappear. If another error appears, diagnose it independently; do not turn off signature, issuer, expiry or subject validation.
