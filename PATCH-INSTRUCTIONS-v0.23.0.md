# BYOC v0.23.0 installation and billing configuration

**Base version:** v0.22.1. Apply this as an overlay to the existing repository. Do not install it into a fresh project.

## 0. Back up first

From the repository root, commit the current code and back up both PostgreSQL databases before applying either migration:

```bash
git add -A
git commit -m "Checkpoint before BYOC v0.23.0 billing"

mkdir -p backups
# Use the same PostgreSQL service and DB credentials already configured in .env.
docker compose exec -T postgres sh -lc 'pg_dump -U "$POSTGRES_USER" -d organizations -Fc' > backups/organizations-before-v023.dump
docker compose exec -T postgres sh -lc 'pg_dump -U "$POSTGRES_USER" -d entitlements -Fc' > backups/entitlements-before-v023.dump
```

Keep backups outside the repository in a protected location as well. Do not run `docker compose down -v`, `docker volume prune`, or delete existing data volumes.

## 1. Extract and merge configuration

Extract the ZIP at the repository root, preserving existing `.env`, secrets, volumes and customer Terraform state. Merge the new variables from `.env.example` into the existing `.env`; do not overwrite it wholesale.

Required billing variables (use real values only in a secret manager or protected `.env`):

```dotenv
APP_ENV=development
RAZORPAY_KEY_ID=rzp_test_REPLACE_WITH_TEST_KEY_ID
RAZORPAY_KEY_SECRET=REPLACE_WITH_TEST_KEY_SECRET
RAZORPAY_WEBHOOK_SECRET=REPLACE_WITH_A_DIFFERENT_WEBHOOK_SECRET
RAZORPAY_API_BASE=https://api.razorpay.com/v1
BILLING_ADMIN_KEY=REPLACE_WITH_RANDOM_64_HEX_CHARACTERS
BILLING_SITE_URL=http://localhost:3000

BILLING_BANK_ACCOUNT_NAME=YOUR_LEGAL_BENEFICIARY_NAME
BILLING_BANK_ACCOUNT_NUMBER=YOUR_ACCOUNT_NUMBER
BILLING_BANK_IFSC=YOUR_IFSC
BILLING_BANK_NAME=YOUR_BANK
BILLING_BANK_BRANCH=YOUR_BRANCH

BILLING_SELLER_LEGAL_NAME=YOUR_REGISTERED_LEGAL_NAME
BILLING_SELLER_ADDRESS=YOUR_REGISTERED_ADDRESS
BILLING_SELLER_STATE_CODE=YOUR_TWO_DIGIT_GST_STATE_CODE
BILLING_SELLER_GSTIN=YOUR_GSTIN
BILLING_SELLER_SIGNATORY=AUTHORIZED_SIGNATORY_NAME
BILLING_SERVICE_ACCOUNTING_CODE=CA_CONFIRMED_SAC
```

Generate the internal reconciliation key with:

```bash
openssl rand -hex 32
```

Never use sample/test credentials in production. Never commit `.env`, API secrets, webhook secrets, bank credentials or `BILLING_ADMIN_KEY`.

## 2. Set up Razorpay Test Mode

1. Complete merchant onboarding and enable the payment methods you intend to offer in Razorpay.
2. In Razorpay Dashboard, switch to **Test Mode** and generate a test API Key ID and Key Secret.
3. Set `RAZORPAY_KEY_ID` to the `rzp_test_...` key and set its matching secret in `RAZORPAY_KEY_SECRET`.
4. Publish the entitlements webhook through a public HTTPS staging/API ingress, for example `https://api.your-domain.example/v1/webhooks/razorpay`.
5. In Razorpay Dashboard → Account & Settings → Webhooks, create the webhook URL and a separate webhook secret. Configure at least `payment.captured` and `payment.failed` events.
6. Put that webhook secret in `RAZORPAY_WEBHOOK_SECRET`. It is not the API Key Secret.
7. Perform successful, failed and abandoned test payments; verify that only a server-confirmed captured payment activates access.

The service creates the order from its stored amount in paise and does not accept browser-supplied prices. Razorpay documents the Orders API amount as the smallest currency unit and the API endpoint is `POST /v1/orders`. See the Razorpay Orders API documentation: https://razorpay.com/docs/api/orders/create/ .

Webhook verification must use the exact raw request body and `X-Razorpay-Signature`. Razorpay's webhook guidance also describes duplicate event delivery; this service uses `x-razorpay-event-id` for durable deduplication. See https://razorpay.com/blog/payment-gateway-webhooks-india/ .

## 3. Configure direct NEFT/RTGS

1. Enter the verified beneficiary account name, account number, IFSC, bank and branch.
2. Make sure the beneficiary is a business account owned by the seller and matches your invoice/receipt legal identity.
3. The customer receives a unique BYOC reference and the exact amount including GST.
4. The customer submits the UTR and transfer timestamp. This only moves the order to pending verification.
5. An authorized operator independently checks the actual bank statement/credit, UTR and exact amount before running the reconciliation CLI.

Review pending transfers:

```bash
export BILLING_ADMIN_KEY="$(your-secret-manager-or-protected-shell-command)"
python scripts/billing_reconcile_v023.py
```

Confirm only after checking the actual bank credit. This command requires all fields and an explicit interactive confirmation:

```bash
python scripts/billing_reconcile_v023.py \
  --confirm ORDER_ID \
  --utr ACTUAL_UTR \
  --amount 35400.00 \
  --notes "Matched bank statement credit" \
  --confirm-bank-credit
```

Type exactly `BANK CREDIT VERIFIED` when prompted. A customer UTR, bank transfer screenshot, or email is not proof of credit. Keep the operator key out of the browser and customer-facing services.

## 4. Tax configuration and receipt document

The pricing contract is 18% GST on the taxable platform fee. The application calculates the amount server-side and splits CGST/SGST for same-state supplies or IGST for inter-state supplies using the configured state codes.

The generated payment document is labelled **Payment Receipt / Advance Receipt Voucher**, not a statutory tax invoice. CBIC's CGST Act Section 31(3)(d) says a registered person receiving an advance for a supply must issue a receipt voucher; the GST invoice rules prescribe its particulars. Have a qualified Indian GST professional confirm registration, service classification/SAC, place-of-supply, rate, treatment of advances, receipt voucher content, subsequent tax invoices, refunds and e-invoicing applicability before live billing. Official references:

- CGST Act / Section 31: https://taxinformation.cbic.gov.in/content-page/explore-act/1000300/1000001/invoice/ACTS
- CBIC GST Invoice Rules: https://cbic-gst.gov.in/gst-invoice-rules.html

Do not enter a guessed GSTIN, SAC, supplier address or state code. The service intentionally refuses checkout until the supplier identity is complete.

## 5. Apply both migrations

After verified backups, run from the repository root:

```bash
make migrate-v023
```

This runs the additive organizations plan-label migration and the entitlements billing migration. The plan-name mapping is label-only:

- Launch → Base
- Growth → Professional
- Business → Enterprise

It does not upgrade a free/trial status or grant paid features. Existing Stripe reference columns are retained for historical compatibility; no new Stripe checkout/webhook is active.

## 6. Build and restart

```bash
docker compose config --quiet
docker compose build --no-cache entitlements-service organization-service dashboard
docker compose up -d --force-recreate entitlements-service organization-service dashboard
docker compose ps
```

Do not recreate or delete PostgreSQL, Keycloak or Redis volumes.

## 7. Validate

```bash
make test-release-v023
make customer-acceptance-preflight
```

On a staging environment, also test a Free organization and a paid test-mode organization. Use real short-lived OIDC access tokens locally; never paste tokens into chat or tickets. Test both yearly and monthly amounts for Base, Professional and Enterprise, both payment methods, webhook retries, bank reconciliation, cancelled bank transfer orders and customer billing isolation.

## 8. Switch to live payments

Only after test-mode, support, legal, tax and security sign-off:

- Complete Razorpay live merchant approval and enable the required payment methods.
- Replace test credentials with the matching `rzp_live_...` Key ID and Key Secret.
- Create the live-mode webhook URL with the `payment.captured` and `payment.failed` events and set the matching live webhook secret.
- Set `APP_ENV=production` and `BILLING_SITE_URL=https://...`.
- Use a unique 32+ character `BILLING_ADMIN_KEY`, production PostgreSQL, HTTPS OIDC/JWKS, exact CORS origins and production quotas.
- Verify the legal supplier/GST configuration and a real bank beneficiary before allowing checkout.

Production startup deliberately rejects test Razorpay keys and incomplete billing configuration.

## Commercial terms implemented

- Free: ₹0, no payment.
- Base: ₹30,000/month equivalent on yearly billing; ₹39,000 for one monthly term.
- Professional: ₹2,00,000/month equivalent on yearly billing; ₹2,60,000 for one monthly term.
- Enterprise: ₹4,00,000/month equivalent on yearly billing; ₹5,20,000 for one monthly term.
- Yearly is 12 months prepaid; monthly is one month prepaid. No automatic debit or renewal.
- Prices on the page exclude GST; checkout adds 18% GST.
- Monthly pricing is 30% above the yearly monthly-equivalent. The mathematically equivalent annual saving versus twelve monthly payments is 23.08%.
