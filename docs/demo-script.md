# 3-minute demo script (Loom)

Setup before recording: stack deployed (`infra/deploy`), assistant synced, Bright Smile connected to
a Google Calendar shown in a second browser tab, phone number attached. Log in as
`admin@bright-smile.demo`. Mic tested. Close other tabs.

| Time | Show | Say (roughly) |
| --- | --- | --- |
| 0:00–0:15 | Overview page | "DentaVoice is an AI receptionist for dental clinics. It answers the phone, books, reschedules and cancels, and hands emergencies to staff. This is what the front desk sees." |
| 0:15–1:05 | Phone call on speaker (or Test agent → Start voice call) | Call the clinic number. Ask for a cleaning "Thursday morning", give name and phone, let it read back and confirm. Point out: the greeting says it's an AI and that the call is recorded. |
| 1:05–1:25 | Google Calendar tab, then Calls page | The event appears in Google Calendar. Refresh Calls: the call is there within seconds with outcome **Booked**, summary, transcript. Open it: per-call latency p50/p95 and cost. |
| 1:25–1:55 | Test agent (text), Spanish | Switch language to Spanish mid-conversation: "¿Pueden atenderme en español?" Then: "Tengo la cara hinchada y me duele mucho." It transfers immediately and the note says **forced by safety rule**. "A deterministic rule runs next to the model, so emergencies always reach a human." |
| 1:55–2:15 | Callbacks page | After hours, transfers become flagged callback messages for the front desk. Mark one done. |
| 2:15–2:35 | Clinic settings; log in as Sonrisa in a private window | "Each clinic has its own hours, services, insurance and language. Data is isolated by Postgres row-level security." Show the Sonrisa dashboard in Spanish (UI in en/es/ru). |
| 2:35–2:55 | Terminal: eval run output | "Every prompt change runs 99 scripted callers in three languages. Booking success and emergency transfers are gated in CI." |
| 2:55–3:00 | README architecture diagram | "Agent config as code, per-call cost and latency, and a HIPAA vendor plan. Links below." |

Backup if the phone line misbehaves: do the booking in Test agent (text) and narrate the same points.
