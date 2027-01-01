# Trial and entitlement model

## Three different states

1. Public visitor: catalogue/sample access only.
2. DevOps Playground participant: 7-day sample CI/CD sandbox with hard resource/time limits; no customer-specific infrastructure blueprint or privileged BYOC operations.
3. Paid subscriber: selected plan entitlements for the verified paid period. The v0.21+ access policy does not grant premium access through a free or founding trial; old trial records remain for audit/history only.

## Entitlement policy

- Paid-plan entitlements are checked server-side on every premium feature request.
- The browser never decides that an organization is paid.
- Payment status is updated only from verified signed gateway webhooks with replay protection and idempotent event handling.
- Historical trial records are preserved for audit/history. They do not grant premium access in v0.21. Any future promotional trial requires a separately approved policy and an explicit entitlement implementation.
- Usage quotas must be enforced by the owning service before workloads are enabled; a displayed allowance is not a security boundary.
- Customer cloud charges remain the customer's responsibility in BYOC.
- Source bundle generation, personalized blueprint, and managed execution are entitlements. Only the implemented capabilities explicitly included in a verified paid plan may be unlocked; unimplemented capabilities remain disabled.


## v0.2 implementation status

- Historical v0.2 behavior allowed an owner to select a plan and request a founding trial. This is legacy behavior and is superseded by the v0.21 pay-only model below.
- Trial creation is idempotent. If entitlements-service is unavailable, the organization remains with `trial_status=pending` until an owner/admin retries.
- In v0.2 only the Architecture Advisor/personalized design features are enabled by the local entitlement service. Source export, managed execution, Git deployment, preview environments, AI/MCP and enterprise controls remain disabled in the code until those capabilities are implemented and tested.


## v0.21.0 freemium and verified billing update

New workspaces are created on Free by default. Visitors can browse public catalogue content, marketing pages, pricing information, and the dashboard preview without a subscription. Free workspaces retain workspace access and usage visibility but do not receive premium execution entitlements. Existing trial records are preserved for historical/audit purposes but no longer grant premium feature access. The browser does not grant or activate paid access. The v0.23.0 billing system uses Razorpay Orders or direct NEFT/RTGS. Razorpay activates access only after server-side signature and captured-payment verification or a valid raw-body-signed captured-payment webhook. A bank UTR submission remains pending until an authorized operator verifies the exact bank credit and reconciles it. Legacy Stripe fields remain for historical compatibility only; Stripe checkout and webhook routes are not active.

Prices, taxes, renewal terms, cancellation/refund terms, usage overages, and service-specific quota enforcement must be approved and configured by the platform operator before public paid launch. No production payment or quota policy should be inferred from the example quotas in code.


## v0.21.0 freemium access model

The website and dashboard page shells are available for public browsing and Free workspaces. Page visibility is not an entitlement: API reads/writes and execution actions must still be checked by the owning backend service. Free workspaces do not receive premium execution entitlements or billable compute quotas. Checkout is enabled only when the relevant Razorpay/bank-transfer configuration and seller tax details are complete. A paid order becomes active only after verified captured Razorpay payment or exact-credit operator reconciliation for a bank transfer.

Workspace membership and preferred workspace selection use the OIDC subject (`sub`) as the stable identity key. PostgreSQL is authoritative; browser storage is a convenience cache only. The existing Compose data volumes must remain stable across upgrades.


## v0.23.0 four-plan commercial billing

Effective 2027-01-01, the public commercial catalogue contains exactly four plans: Free (₹0), Base (₹35,000/yearly monthly-equivalent), Professional (₹95,000/yearly monthly-equivalent), and Enterprise (₹1,75,000/yearly monthly-equivalent). Monthly billing remains 30% above each yearly monthly-equivalent: ₹45,500, ₹1,23,500 and ₹2,27,500 respectively. Yearly checkout prepays twelve months; monthly checkout prepays one month. Prices displayed on the website exclude GST; the server adds 18% GST at checkout and computes intra-state CGST/SGST or inter-state IGST from verified billing/supplier state information. The mathematically equivalent saving for yearly billing compared with twelve monthly payments is 23.08%, not 30%.

Razorpay and NEFT/RTGS are both available for every paid plan after configuration. Base recommends Razorpay; Professional and Enterprise recommend bank transfer. Professional is the highlighted recommended plan. There is no auto-renewal or automatic debit. Refunds and statutory tax treatment must follow the seller's approved policies and Indian GST advice; the generated document is a payment/advance receipt voucher snapshot, not a promise that all subsequent tax-invoice obligations are automated.
