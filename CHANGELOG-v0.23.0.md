# BYOC v0.23.0 — Razorpay, NEFT/RTGS and four-plan INR billing

## Commercial catalogue

- Replaces public legacy plan names with exactly four plans: Free, Base, Professional and Enterprise.
- Yearly billing is the default and charges 12 months upfront at the annual monthly-equivalent rate.
- Monthly billing charges one month upfront at a 30% uplift.
- Professional is flagged as the recommended / best-value plan.
- Both Razorpay and direct NEFT/RTGS are offered for every paid plan when both payment channels are configured.
- The Free plan has no payment method or checkout requirement.
- 18% GST is calculated server-side and broken into CGST/SGST or IGST from configured supplier and customer state codes.
- No auto-renewal or automatic debit is created.

## Payment safety

- Razorpay orders are created by the backend in INR paise using server-owned plan prices.
- Browser callback signatures are verified server-side and payment status/amount/currency are fetched from Razorpay before activating paid entitlements.
- Signed Razorpay webhooks verify the raw body, store provider event IDs and reject altered duplicate payloads.
- Open checkout orders are deduplicated, with a partial unique database index preventing concurrent multiple open orders for one organization.
- Bank transfer UTR submission does not activate access. An authorized billing operator must confirm the actual bank credit and exact amount.
- Customers may cancel a bank-transfer instruction only before submitting a UTR.
- A payment receipt / advance receipt voucher snapshot is produced after payment confirmation. Statutory treatment must be approved by the seller's GST adviser.

## Existing workspace migration

- Maps Launch → Base, Growth → Professional and Business → Enterprise in the organizations and entitlements databases.
- Plan-name changes do not activate paid entitlements, create a new subscription, extend a trial or change a free status.
- Legacy Stripe reference columns remain for historical records; no new Stripe checkout or webhook route is active.
