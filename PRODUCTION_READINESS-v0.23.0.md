# BYOC v0.23.0 production readiness

## Implemented in this patch

- Four-plan INR catalogue: Free, Base, Professional, Enterprise.
- Yearly default / monthly toggle, with prices and GST breakdown.
- Server-priced checkout in paise; GST amount and intra/inter-state tax split are calculated server-side.
- Razorpay order creation, browser callback HMAC verification, server-side payment fetch and captured-only entitlement activation.
- Razorpay raw-body webhook signature validation, event ID deduplication, payload collision detection and paid-state idempotency.
- NEFT/RTGS bank beneficiary instructions, unique payment reference, UTR submission, pending reconciliation and admin-only exact-credit activation.
- Customer cancellation of an unpaid bank transfer only before UTR submission.
- DB partial unique index and application guards allowing at most one open payment order per organization, including concurrent checkout protection.
- Receipt / advance receipt voucher snapshot generated after payment is confirmed.
- Operator reconciliation CLI with explicit bank-credit confirmation.
- Additive migrations for entitlements billing records and legacy organization plan labels.
- Legacy Stripe identifiers retained only as historical DB fields; active Stripe checkout UI/routes are not used.

## Pricing contract

All displayed prices are platform fees exclusive of GST. Yearly means the displayed annual monthly-equivalent multiplied by 12 and charged upfront. Monthly means one month at 1.30x the yearly monthly-equivalent. Checkout calculates and shows GST 18% and total payable. No auto-renewal or automatic debit.

| Plan | Yearly monthly-equivalent | Annual taxable | Annual incl. GST | Monthly taxable | Monthly incl. GST |
|---|---:|---:|---:|---:|---:|
| Free | ₹0 | ₹0 | ₹0 | ₹0 | ₹0 |
| Base | ₹30,000 | ₹3,60,000 | ₹4,24,800 | ₹39,000 | ₹46,020 |
| Professional | ₹2,00,000 | ₹24,00,000 | ₹28,32,000 | ₹2,60,000 | ₹3,06,800 |
| Enterprise | ₹4,00,000 | ₹48,00,000 | ₹56,64,000 | ₹5,20,000 | ₹6,13,600 |

The 30% monthly uplift translates to a 23.08% saving for yearly billing versus paying the monthly rate for 12 months. The marketing copy uses the mathematically correct 23.08% value.

## Automated validation run in this build environment

- Full individual backend service suites: platform-common 6, catalog 7, entitlements 44, organizations 12, architecture advisor 32, GitHub 24, pipeline 24, deployment 23, infrastructure 43, provisioning 80.
- Script suites: volume persistence 4, customer acceptance unit 10, billing reconciliation CLI 11.
- Additional focused payment tests include server-side price/GST calculation, Razorpay signature/status checks, webhook duplicate/collision behavior, bank UTR and operator reconciliation, cancel-before-UTR behavior and duplicate-open-order prevention.
- Dashboard route and product checks pass (22 destinations / product-surface contract).
- TypeScript/TSX syntax transpilation passes for 42 source files.
- Python compilation and shell syntax checks pass.
- `docker compose config` could not run here because Docker CLI is unavailable.
- `npm run lint` / full Next.js production build could not complete in this environment because local type-definition dependencies (`@types/node`, `@types/react`, `@types/react-dom`) were unavailable. Run `npm ci`, `npm run lint` and `npm run build` in the repository's normal network-enabled WSL environment before promotion.
- The aggregate `make test` command was terminated during the pipeline suite in this execution environment; the pipeline, deployment, infrastructure and provisioning suites were subsequently run individually and passed.
- No live Razorpay order/payment/webhook was executed, no bank credit was received/reconciled and no live customer tax document was issued here.

## External launch gates — not claimed complete

1. Complete Razorpay merchant onboarding, activate the actual payment methods, use test keys first, then approved live keys. Verify the live webhook through a public HTTPS ingress. Razorpay's order/payment flow requires server-side order creation and payment verification; a browser success callback alone is not proof of captured funds. See https://razorpay.com/docs/api/orders/create/ and https://razorpay.com/blog/payment-gateway-webhooks-india/ .
2. Configure real beneficiary bank details and a protected operator process. Reconcile actual credits from the bank statement; do not auto-activate from UTR alone.
3. Have a qualified GST adviser approve GST registration, SAC, place-of-supply logic, advance receipt-voucher wording, subsequent tax invoices, refund vouchers and other tax treatment. CBIC Section 31(3)(d) requires a receipt voucher or other document when an advance is received for a supply; see https://taxinformation.cbic.gov.in/content-page/explore-act/1000300/1000001/invoice/ACTS and https://cbic-gst.gov.in/gst-invoice-rules.html .
4. Complete a refund/cancellation policy and an operator-controlled refund process before public launch. This patch handles unpaid bank-order cancellation but does not automate Razorpay refunds or bank refunds.
5. Complete the full Next.js production build and browser-based checkout tests on the actual deployment.
6. Run a live-mode launch checklist with accounting, support contacts, dispute handling, settlement reconciliation, alerting and incident response.

## Configuration required before paid checkout is exposed

- Razorpay Key ID, Key Secret and a separate Webhook Secret.
- Razorpay webhook publicly reachable over HTTPS, with `payment.captured` and `payment.failed` configured.
- Verified NEFT/RTGS beneficiary details.
- Random `BILLING_ADMIN_KEY` (32+ chars) and restricted access to the reconciliation CLI.
- Legal seller name/address, state code, GSTIN, SAC/service accounting code and authorized signatory approved by a tax professional.
- HTTPS production site URL, Postgres, production OIDC/JWKS, exact CORS origins, internal service secrets and production usage quotas.

## Important accounting note

Razorpay processing fees are borne by BYOC and reduce the merchant settlement; they are not added as an undisclosed checkout surcharge. These published prices are the taxable platform fee, not a guaranteed post-gateway-fee net settlement. Reconcile provider fees and their GST separately in the seller's accounts.
