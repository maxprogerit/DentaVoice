# BAA plan: vendors in the PHI path

Status: plan for a production launch. The public demo uses **synthetic data only** and none of the
agreements below are signed yet.

Research date: 2026-11-26. Sources are the vendors' own pages, linked in each row. Anything those
pages do not state is marked **UNVERIFIED** and must be confirmed in writing with the vendor
before real patient data flows.

## What counts as PHI here

Every call is treated as PHI: caller audio, transcripts, summaries, caller phone number, patient
name, appointment time + reason category, and callback messages. DentaVoice stores these
encrypted (AES-256-GCM, per-clinic data keys wrapped by a KMS key in production), never logs
them (enforced by `backend/tests/test_phi_logging.py`), and keeps them out of URLs.

## PHI data flow

```
Caller ──(PSTN)──► Twilio number ──► Vapi ──► Deepgram (speech-to-text)
                                       ├──► OpenAI GPT-6 Luna (LLM)
                                       ├──► ElevenLabs (text-to-speech)
                                       └──► DentaVoice API on AWS ──► RDS Postgres (encrypted)
                                                                 └──► Google Calendar (clinic's calendar)
```

## Vendor table

| Vendor | Role | BAA available? | Required plan / how | Required configuration | Risks and open points |
| --- | --- | --- | --- | --- | --- |
| **Twilio** | Phone number, PSTN carrier into Vapi | Yes. Customers "must execute a Business Associate Addendum (BAA)" for PHI workflows ([Twilio and HIPAA](https://www.twilio.com/en-us/hipaa)). | "Security Edition or Enterprise Edition" (same page). Price: **UNVERIFIED**. | Use only listed services. The [HIPAA Eligible Services list](https://twil.io/HIPAA-eligible-products-and-services) (updated June 30, 2026) includes Twilio Phone Numbers, Programmable Voice, SIP Interface / Secure Trunking, Call Recordings and Storage, Call Transcription. Starred items must follow [Architecting for HIPAA on Twilio](https://twil.io/architecting-for-hipaa). | Whether the number is a Twilio number imported into Vapi or Vapi-provisioned changes who is the telephony BA: we plan a Twilio number we own, imported into Vapi. Required account settings from "Architecting for HIPAA" (debugger logs, recording retention): **UNVERIFIED** (guide not machine-readable at research time). We do not enable Twilio recording; Vapi handles the call. |
| **Vapi** | Voice orchestration; routes audio to STT/LLM/TTS; calls our webhook | Yes. "HIPAA is available as a paid compliance add-on with Usage only or any Success Package." BAA is emailed for signature after enabling it in Dashboard → Billing & Payment → Packages → Add-ons ([Vapi HIPAA](https://docs.vapi.ai/security-and-privacy/hipaa)). | Paid HIPAA add-on. Price: **UNVERIFIED** (not on the official page). Cannot be enabled via API. | HIPAA mode is organization-wide: "limits the organization to compatible model, voice, and transcriber providers"; recordings/logs go to private HIPAA storage. HIPAA mode and ZDR are mutually exclusive. **PHI may only go through `/call`**: no PHI in assistant prompts or phone-number labels (our assistant config contains clinic facts only; per-call `variableValues` carry clinic context, never patient data). We also set `compliancePlan.hipaaEnabled` in the prod assistant. | **Biggest open risk:** whether OpenAI GPT-6 Luna (our model, `gpt-6-luna`), Deepgram Nova-3 and ElevenLabs Flash v2.5 are on Vapi's HIPAA-compatible provider list ([Trust Center](https://security.vapi.ai/item/hipaa)): **UNVERIFIED**. If a provider is not allowed, options are bring-your-own keys on our own BAA-covered accounts (the page requires "HIPAA-compliant accounts with external providers when providing keys") or a different provider. Vapi's BAA does not state that it covers third-party providers. |
| **Deepgram** | Speech-to-text (Nova-3, `multi`) | Yes. "We can provide our Business Associate Agreement to such customers upon request" ([Data Privacy Compliance](https://developers.deepgram.com/docs/data-privacy-compliance)). | Contact Deepgram. Plan requirement and price: **UNVERIFIED**. | Default is to retain audio and transcripts for model improvement; `mip_opt_out=true` per request gives zero retention ([Your data](https://developers.deepgram.com/trust-security/your-data)). Account-wide enforcement is "contact us". Use a US regional endpoint for residency. | When Vapi calls Deepgram, whether Vapi sends `mip_opt_out=true` (or uses its own BAA-covered Deepgram account) is **UNVERIFIED**. If we bring our own Deepgram key, request account-wide opt-out enforcement. |
| **ElevenLabs** | Text-to-speech (Flash v2.5) | Yes, "only available for Enterprise tier subscriptions" ([ElevenLabs HIPAA](https://elevenlabs.io/docs/eleven-agents/legal/hipaa)). | Enterprise. Price: **UNVERIFIED**. | Zero Retention Mode, per request with `enable_logging=false`, covers `/v1/text-to-speech/` and the TTS WebSocket; Enterprise only ([Zero Retention Mode](https://elevenlabs.io/docs/eleven-api/resources/zero-retention-mode)). | The HIPAA page is written for ElevenAgents. Whether the BAA covers the plain TTS API, and whether Vapi sends `enable_logging=false`, are **UNVERIFIED**. TTS input is the assistant's reply text, which can contain names and times (PHI). Fallback if this can't be confirmed: a Vapi-listed HIPAA-compatible voice. |
| **OpenAI** | LLM (GPT-6 Luna via Vapi; also the text simulator and evals) | Yes. Organization admins accept the standard BAA self-serve by turning on HIPAA compliance support in the API Platform organization settings; otherwise email baa@openai.com ([OpenAI BAA help](https://help.openai.com/en/articles/8660679-how-can-i-get-a-business-associate-agreement-baa-with-openai)). | Self-serve for eligible orgs. The toggle "can't be turned off" once enabled. Price/minimums: **UNVERIFIED**. | API services without Modified Retention (for example Zero Data Retention) "are not Eligible Services" for PHI, and Modified Retention must be active "for each relevant Org ID and Project" ([BAA](https://cdn.openai.com/osa/baa.pdf), [HIPAA guide](https://cdn.openai.com/osa/baa-hipaa-guide.pdf)). We use Chat Completions with function tools only; keep the prod project separate from dev/staging. | Whether `/v1/chat/completions` with function tools is on the current ZDR-eligible endpoint list: **UNVERIFIED**, confirm before go-live. GPT-6 Luna **through Vapi** (Vapi as intermediary, Vapi's own OpenAI keys vs. ours) is not addressed by OpenAI's BAA: **UNVERIFIED**. Evals and the simulator never use real PHI (synthetic personas only), so they can run on a non-HIPAA project. |
| **AWS** | Hosting (prod design: ECS Fargate, RDS PostgreSQL, KMS, Secrets Manager, CloudWatch Logs, ALB, ACM, ECR, WAF, S3) | Yes. "AWS has a standard Business Associate Addendum (BAA)", accepted in AWS Artifact ([AWS HIPAA](https://aws.amazon.com/compliance/hipaa-compliance/)). | Any account; accept the BAA in AWS Artifact before PHI. | All services in our design are on the [HIPAA Eligible Services Reference](https://aws.amazon.com/compliance/hipaa-eligible-services-reference/) (updated Nov 16, 2026): ECS, Fargate (ECS/EKS engines), RDS (PostgreSQL engine), KMS, Secrets Manager, CloudWatch Logs, Elastic Load Balancing, S3, ACM, ECR, WAF, VPC. "Customers still must configure these services consistent with HIPAA requirements." | Encryption at rest for RDS, logs, S3; TLS everywhere; separate prod account. See `infra/terraform`. |
| **Google Workspace** (clinic-side) | Clinic's Google Calendar receives booked events (service + first name/initial + callback phone) | Yes. Admins "review and accept a BAA" in the Admin console under Account settings → Legal and compliance ([Google Workspace HIPAA](https://knowledge.workspace.google.com/admin/compliance/hipaa-compliance-with-google-workspace-and-cloud-identity)). | The **clinic** accepts Google's BAA for its own Workspace. | Use a Workspace account (not consumer Gmail) with the BAA accepted. | Whether Google Calendar is in the "HIPAA Included Functionality" list: **UNVERIFIED** (the list page redirected at research time). Our OAuth app reads free/busy and writes events; minimal event content by design. |

## Configuration checklist before real PHI

1. Sign BAAs: Twilio (Security/Enterprise Edition), Vapi (HIPAA add-on), Deepgram, ElevenLabs (Enterprise), OpenAI (HIPAA support + Zero Data Retention on the prod project), AWS (Artifact). Each clinic accepts Google's Workspace BAA.
2. Confirm every **UNVERIFIED** row in writing; re-check Vapi's provider list against our model/STT/TTS choices.
3. Vapi: enable HIPAA mode for the **prod** organization only (dev and staging use separate Vapi orgs with synthetic data).
4. Deepgram `mip_opt_out` and ElevenLabs zero retention on every request (via Vapi or our own keys).
5. Production stack per `infra/terraform`: KMS key wraps the per-clinic data keys; RDS, logs and backups encrypted; no public DB.
6. Keep the PHI-in-logs test green in CI; no error tracker until it has a scrubbing hook equivalent to `app/core/logging.py`.
7. Audit: transcript views are logged in `audit_log`; review access quarterly.

## Out of scope for this plan

Legal review of the BAAs themselves, state privacy laws beyond HIPAA, patient consent wording for
call recording per state (our greeting discloses the AI and recording on every call).
