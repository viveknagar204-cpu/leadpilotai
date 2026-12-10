# Compliance notes

**This is a software configuration, not legal advice.** Laws change and depend on facts (relationship, content, recipient type).
Have counsel review before activating a country. The platform's job is to make the safe path the default and to leave evidence.

## Hard rules (cannot be configured away)
- A public phone/email is **never** consent. Consent is a separate, channel-specific record with evidence (source), basis, and expiry.
- Suppression always wins: address, whole domain (`@example.com`) or all channels. Withdrawal auto-suppresses. A suppressed recipient
  cannot be re-opted-in until an admin removes the suppression.
- Text/SMS, phone calls and LinkedIn are **never automated** (no connector exists). WhatsApp: express consent only, approved
  templates for business-initiated messages, free text only inside the 24-hour window opened by an inbound message.
- Email always carries sender name, postal address and a one-click unsubscribe link; sending is blocked until the sender identity is set.
- Every message is reviewed and approved by a person; editing resets approval; unsupported claims (losses, revenue, guarantees) are rejected.
- Country inactive until the **owner** records a reviewer name, a note and an explicit legal-review confirmation. All sends fail closed.
- Emergency stop pauses all campaigns and blocks every send immediately, including mid-batch; resuming outreach does not restart campaigns.

## Starting configuration per country (see `app/services/compliance.py`)
- **Canada (CASL):** express or valid implied consent; implied consent from an existing relationship lapses after 24 months, from an
  enquiry after 6 months; sender identification and unsubscribe required. Quebec French-language rules may apply.
- **United States:** CAN-SPAM is opt-out by statute, but this platform defaults to requiring documented permission; an owner can relax
  *email only* after legal review (suppression and unsubscribe still apply). TCPA channels (text, calls) can never be relaxed.
- **India:** DPDP Act consent for personal data; WhatsApp opt-in; TRAI rules (DLT, DND) make SMS/calls manual only.
- Any country added without rules gets the strictest defaults.

## Data sources
Google Places: the organization's own key; Google's terms restrict storing and reusing Places content, so confirm your use is
permitted (consider storing only `place_id` long-term). Website review respects robots.txt and never bypasses logins, CAPTCHAs or blocks.
