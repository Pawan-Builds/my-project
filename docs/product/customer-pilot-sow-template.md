# Customer pilot statement of work — template

> Draft template only. Have qualified counsel review the MSA, DPA, security schedule, cloud-authority and liability terms before use.

## 1. Parties and period

- Customer legal name: `[customer legal name]`
- BYOC contracting entity: `[registered legal entity]`
- Pilot start/end: `[dates]` (normally 2–4 weeks)
- Customer project owner: `[name/role]`
- BYOC delivery owner: `[name/role]`

## 2. Customer outcome

The pilot will validate one explicitly supported non-production infrastructure workflow and its operational evidence. It is not a general cloud migration, unrestricted Terraform execution, full application-platform replacement or compliance certification.

## 3. In-scope work

Choose and record exact items before kickoff:

- [ ] Read-only discovery for specified account/project/subscription and region(s).
- [ ] One approved resource template and exact provider/resource type.
- [ ] One saved-plan review, with customer-supplied monthly cost delta and matching FinOps budget context.
- [ ] GitHub connection/repository selection, limited to the agreed repository.
- [ ] Pipeline integration or real build/deploy validation only where explicitly supported and proven in staging.
- [ ] Source-labelled spend import and one budget/showback report.
- [ ] Audit-evidence export and operator handover.

Out-of-scope items must be listed: `[items]`.

## 4. Customer responsibilities

- Own and pay the cloud provider directly.
- Create the customer-owned account/project and least-privilege roles, state backend and required quotas.
- Review all planned resource actions and explicitly approve any apply.
- Supply a cloud billing export or approved read-only billing access and verify source/currency/period.
- Provide test data and an engineering contact; approve maintenance windows and rollback conditions.
- Maintain backups and confirm that the environment is non-production unless separately agreed.

## 5. BYOC responsibilities

- Operate the agreed control-plane services and disclose service boundaries.
- Use only the named permissions, supported provider/resource templates and agreed execution mode.
- Maintain tenant scoping, audit evidence and the change-review sequence.
- Notify the customer of blockers, failed verification and uncertain apply/reconciliation states.
- Return pilot evidence and remove/revoke pilot access according to the agreed offboarding checklist.

## 6. Acceptance criteria

Acceptance must be objective and evidenced:

1. Customer confirms target account identity and least-privilege access.
2. Read-only inventory covers the exact agreed scope and shows source/last-seen timestamps.
3. The selected plan hash, cost review and configuration binding match before approval.
4. Customer-authorized execution completes for the exact supported template, with post-apply verification—or is safely blocked and documented if preconditions fail.
5. FinOps totals reconcile to the provided source and remain separated by currency; estimates are clearly labelled.
6. Audit evidence identifies actor, plan/review digests and execution outcome.
7. A handover checklist, known limitations and rollback/offboarding instructions are delivered.

A pilot is not accepted merely because the dashboard displays a green status. Customer sign-off: `[name/date]`.

## 7. Commercial terms

- Pilot fee (pre-GST): `[amount]`
- GST: as invoiced under applicable tax configuration.
- Payment milestone: `[advance/payment terms]`
- Annual subscription conversion credit, if any: `[amount and deadline]`
- Expenses and customer cloud charges are excluded unless agreed separately.

## 8. Data, security and support

- Approved environments/accounts: `[scope]`
- Access method/role ARNs/identities: `[scope; never paste secrets here]`
- Log and cost-data retention: `[period]`
- Incident contact and response hours: `[details]`
- Subprocessors/data locations: `[details]`
- Data export/deletion date: `[date]`
- MSA, DPA, privacy notice and security schedule: `[document references]`

## 9. Exit and offboarding

List access revocation, agent removal, key rotation, report delivery, data export/deletion, retained audit obligations and any customer-owned resources/state that remain. No BYOC-owned operation should silently destroy customer resources.
