*AI Sales and Order Assistant for Social Media Businesses · Project Documentation v7*

# Phase 1: Core Agent that Does Real Work

**Goal:** Build the foundation: a working text-based sales assistant that takes orders from message to saved order.

## Features Included

| ID | Feature | Scope in this phase |
|---|---|---|
| F01 | Message Gateway | Full |
| F02 | Language Understanding | Basic Bangla, English and Banglish through Gemini |
| F03 | Intent and Detail Extraction | Full |
| F09 | Product, Price and Stock Answers | Full |
| F10 | Order Taking | Full, with Cash on Delivery only |
| F11 | Delivery Charge Calculation | Zone-based and free-delivery threshold |
| F15 | Owner Notifications | New order and system failure alerts |
| F25 | Shop Setup | Simple: Google Sheets or CSV import and a configuration file |
| F29 | Personalization | Style presets (casual and short, balanced, professional and detailed) and the greeting rule, set in the configuration file |
| F30 | Universal Social Adapter | One adapter with the common message format, starting with the Facebook profile |
| F43 | Adapter Profile Library and Test Kit | The profile format, the Facebook profile and the test kit |
| F44 | Message Batching | Basic: a fixed quiet time (about 5 seconds), no wait for button taps, and one reply for the whole batch |
| F31 | Channel Policy Engine | Facebook rules: 24-hour window, message types, private replies |
| F36 | Google Connection and Access | Basic: the owner shares the Google files with the system |
| F37 | Google Sheets Catalog and Business Data Sync | Products, stock, offers and delivery rules, with column mapping and checks |
| F38 | Google Sheets Write-Back | Confirmed orders added to the Orders sheet |

Prices and stock come only from the database from the first day.

## Not in This Phase

Voice, images, documents, knowledge base, payment methods other than COD, calling agent, courier booking, follow-ups, and the owner panel.

## Deliverables

- Rust adapter and Python agent service running together.
- Product, customer and order data stored in PostgreSQL.
- Complete flow from the first message to a saved order.
- Owner notification for every new order.

## Done When

- A test customer can ask about price and stock, place an order with the Confirm button, and the order appears in the database.
- 20 out of 20 test price and stock questions are answered with the correct database values.
- Duplicate Facebook events never create duplicate orders.
- The owner receives a notification within 10 seconds of a confirmed order.
- Invalid phone numbers and incomplete addresses are rejected and asked again.
- Every new chat starts with a greeting, and replies follow the chosen style preset (short and casual, or long and professional).
- The Facebook channel works through the Universal Social Adapter and its profile, so another channel can be added later with only a new profile and no change to the adapter or the agent logic.
- Four short messages sent in a row get **one** combined reply after the quiet time, not four replies. A button tap is answered at once. A message that arrives after the batch closed but before the reply is sent is added to the batch and the first draft is discarded.
- If the timer service is stopped, messages are answered one by one and none is lost.
- The adapter test kit runs against a mock platform and passes: verification, receive, duplicate event, send, rate limit, expired token and closed reply window.
- The Policy Engine blocks a test message that is outside Facebook's reply window.
- A price changed in the Google Sheet is used by the agent after the next sync (default: within 5 minutes). Rows with errors are skipped and reported, and never reach customers.
- A confirmed order appears in the Orders sheet within a minute, and is never written twice.

## Evidence to Collect

System running, sample chat, order saved in the database, owner notification.

> [ Insert screenshots here ]

---

[← End-to-End Scenarios](20_End_to_End_Scenarios.md) | [Index](00_README.md) | [Phase 2: Multimodal and Smarter AI →](22_Phase_2_Multimodal_AI.md)
