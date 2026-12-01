*AI Sales and Order Assistant for Social Media Businesses · Project Documentation v8*

# 6. Features: Sales Intelligence and Engagement

These features bring in new customers and recover customers who would otherwise be lost. All messages here follow Meta's messaging policies and the customer's consent (see the rules in each feature).

---

## F16 Comment-to-Inbox (Phase 4)

**Purpose:** Turn public comments such as "price?" into private sales conversations.

**Trigger:** A customer comments on a Page post and the comment shows buying interest.

**How it works**
1. The gateway receives the comment event (F01).
2. The system decides whether the comment shows buying interest. It first checks keywords (price, dam, koto, details, inbox, ডাম) and uses Gemini for unclear comments.
3. The owner can link each post to a product in setup (F25). If a link exists, the agent already knows which product the customer means.
4. The agent posts a short public reply, for example: "Thank you! We have sent you the details in your inbox."
5. The agent sends a private message using Messenger's private reply feature, starting the normal conversation. For example: "Hello! You asked about the Black Polo. The price is 850 taka. Would you like to order?"
6. From here the chat follows the normal pipeline.

**Rules**
- One public reply and one private reply per comment.
- The system ignores the Page's own comments, spam and abusive comments, and comments from people already in an active chat (it continues the chat instead).
- The private reply must be sent within the time window allowed by Meta.
- Price can be shown publicly only if the owner turns this on. The default is to share price in the inbox.
- Comments written during a live video are handled by Live Sale Mode (F46) instead, which also reserves stock.

**How comment-to-inbox works on each channel**

| Channel | What the agent does |
|---|---|
| Facebook | Public reply, then one private reply to start the chat (within Meta's allowed time, currently 7 days) |
| Instagram | Public reply, then one private reply. It arrives in the customer's inbox, or in the Requests folder if they do not follow the account. The chat continues only if the customer replies |
| X | Public reply to the post, with an invitation to send a direct message. A direct message is sent only where the platform and the customer's settings allow it |
| LinkedIn | Public reply to the comment, with an invitation to message the Page or to use another channel. No automatic private message is sent |
| WhatsApp | No public comments. Instead, posts, ads and the website use a click-to-chat link or QR code that opens the WhatsApp chat |

**If something goes wrong:** If the private reply cannot be sent, the public reply asks the customer to message the Page, and the event is logged.

---

## F17 Lost-Sale Tracking (Phase 4)

**Purpose:** Record **why** a customer did not buy, so the system can bring them back when the reason is removed.

**Trigger:** A conversation about a product ends without an order. This is detected when the customer says they will not buy, stops replying after seeing a price or delivery charge, or cancels.

**How it works**
1. **Detect the reason.** Gemini analyses the last messages and classifies the reason:

| Reason | Examples of what the customer says |
|---|---|
| Price too high | "dam onek beshi", "too expensive", asks for discount, stops after price |
| Delivery charge too high | "delivery charge beshi", stops after delivery charge |
| Out of stock | Wanted size or color not available |
| Other | "I will think", "later", no reason |

2. If the reason is clear, it is saved with a confidence score.
3. If the customer hesitates but gives no reason, the agent may ask one gentle question: "Is the price or delivery charge the concern? I can notify you if there is an offer." The agent asks **once** and never pushes.
4. The system saves: customer, product, reason, the price and delivery charge shown at that time, and whether the customer agreed to be notified. The record is also added to the Lost Sales tab of the owner's Google Sheet, if connected (F38).

**Rules**
- A lost sale is only used for alerts if the customer **agreed to be notified**, or if the alert can be sent within Meta's rules for that conversation.
- The agent does not guess the reason when confidence is low. It saves "Other".
- The customer can say "stop" at any time and will not be contacted again.

---

## F18 Offer and Free-Delivery Win-Back Alerts (Phase 4)

**Purpose:** Win back customers when the reason they left disappears.

**Trigger:** The owner creates or starts an **offer** (price drop or discount on a product) or a **free-delivery campaign** (for an area, minimum order, or date range).

**How it works**
1. The owner creates the offer or campaign in setup (F25) or in the Offers tab of the shop's Google Sheet (F37), with start and end dates.
2. The system searches for matching lost sales:
   - **Offer on a product:** customers who left that product because of **price**.
   - **Free delivery:** customers who left because of **delivery charge**, in the matching area or order amount.
3. Eligibility is checked for each customer:
   - They agreed to be notified, and have not said "stop".
   - The new price or delivery charge is a real improvement. The owner sets a minimum discount that triggers an alert (default: 5%).
   - They have not received an alert in the last 7 days (default).
   - The offer is still active and the product is in stock.
4. Gemini writes a short personal message using verified facts. Example: "Good news! The Black Polo you liked is now 700 taka, down from 850. Reply YES and I will place your order."
5. If the customer replies "YES", the order flow (F10) starts with the product and details already known.
6. The result (alert sent, replied, ordered) is saved.

**Rules**
- Maximum 2 alerts per lost sale. After that the record is closed.
- The message states the real offer price from the database. The agent never invents a discount.
- Whether a message may be sent outside the reply window is decided per channel by the Channel Policy Engine (F31). On WhatsApp an approved message template and customer opt-in are required. On Instagram, one-time notifications and sponsored messages are not available. On Messenger, only the allowed message types are used. On X and LinkedIn, only paths the platform allows are used. The exact methods are confirmed against each platform's current policy during implementation.
- Customer consent is **per channel**. Consent given on one channel does not allow messages on another (see F33).
- The owner can turn alerts off per product or campaign.
- No promotional message is sent to a customer whose conversation reached temperature Level 3 or higher in the last 7 days (F45).

**Example**
> A customer left because the delivery charge was 130 taka. The owner starts free delivery over 1500 taka this weekend. The agent messages: "This weekend delivery is free for orders above 1500 taka. Your Black Polo and the matching cap total 1650 taka. Shall I order them for you?"

---

## F19 Abandoned Order Follow-up (Phase 4)

**Purpose:** Remind customers who started an order but did not finish it.

**Trigger:** The order has passed the product-chosen step, but there has been no customer reply for 30 minutes (default).

**How it works**
1. A background worker finds stalled orders.
2. **Reminder 1** (after 30 minutes): a friendly nudge that mentions the product and the next missing step. Example: "You are one step away from your order. May I have your delivery address?"
3. **Reminder 2** (after about 20 hours, before the 24-hour window closes): a final reminder.
4. If the customer replies, the order continues from where it stopped.
5. If there is no reply after reminder 2, the order is closed as abandoned and the reservation is released.

**Rules**
- Maximum 2 reminders per order, sent only while the channel's reply window is open (24 hours on Messenger, Instagram and WhatsApp, see F31).
- No reminders at night (default quiet hours: 10:00 PM to 8:00 AM). They are sent after quiet hours end, if still inside the window.
- Reminders stop immediately if the customer says stop or cancels.
- No reminder is sent while the customer's conversation is hot (temperature Level 3 or higher, F45).
- Orders reserved during a live sale use the live hold time and reminder rules (F46), not these.

---

## F20 Restock Alerts (Phase 4)

**Purpose:** Tell customers when a product they wanted is available again.

**Trigger:** A customer asks for an out-of-stock product, and later stock becomes available.

**How it works**
1. When the product is out of stock, the agent offers: "It is out of stock now. Shall I notify you when it is back?"
2. If the customer agrees, the request is saved with the product, size and color.
3. When the owner updates stock and the item is available again, the system finds waiting customers.
4. Each customer receives one message: "The Black Polo (M) you asked for is back in stock. Would you like to order it?"
5. If the customer replies, the order flow starts.

**Rules**
- Only customers who agreed are notified, once per restock.
- Stock is not held for waiting customers. It is first come, first served.
- Delivery of the alert follows the same channel rules as F18 (F31).

---

## F46 Live Sale Mode (Phase 4 on Facebook Live, Phase 5 on Instagram Live)

**Purpose:** Many sellers sell during live videos. Viewers comment "M 2 pcs", "nibo", or "booked", and the seller reads hundreds of comments by hand. Orders are missed, mistakes happen, and the same item can be sold twice. Live Sale Mode turns live comments into **reserved orders in real time**, first come first served, and moves each buyer to a private chat to complete the order.

**Trigger:** The owner starts a **live session** in the dashboard, and customers comment on the live video.

**How it works**
1. **Before the live:** the owner creates a **live session** in the dashboard (F25) with:
   - the Page's live video (picked or detected automatically),
   - the **products for the session**, each with its **live price** and **live stock** (the quantity set aside for the live),
   - the rules: the maximum quantity for each customer (default: 3), the **hold time** to confirm an order (default: 30 minutes), whether advance payment is needed for first-time buyers, and whether public replies are on.
2. **During the live:** the host uses the **Live Control** screen, on a phone or laptop:
   - **Now showing:** one tap sets the current product. A product code shown on screen (for example "P12") can also be used.
   - A **live feed** of claims: customer name, product, size, quantity and status.
   - **Stock left** for each product, in large numbers.
   - Buttons: Mark sold out, Close claims, Pause the assistant, Edit the live price.
3. **Reading comments.** Every comment arrives through the adapter (F30). A fast code parser reads the usual forms: buying words ("nibo", "booked", "mine", "+1", "done"), a product code or name, size and color, and quantity ("2 pcs", "duita"), including Bangla digits and Banglish. Gemini helps only with unclear comments, and its answer is checked against the session's product list.
4. **Which product?** If a comment names no product, it is linked to the product that was "now showing" at the **time of the comment**, with a few seconds of tolerance, because viewers comment a little late.
5. **Questions** such as "dam koto?" or "size ki ache?" are answered from the session data with a short public reply (if allowed), or shown to the host. They are not counted as orders.
6. **Reserving stock.** A valid claim creates a **draft order** and reserves stock at once. The reservation uses a **lock in the database**, in the order of the comment time, so two buyers can never get the last item. The result of each claim is one of:

| Result | Meaning |
|---|---|
| Reserved | The item is held for the buyer |
| Needs details | The size, color or quantity is missing. The private chat asks for it |
| Waitlisted | The live stock is finished. The buyer joins the waitlist |
| Not allowed | Over the limit for each customer, or a blocked customer |

7. **Private chat.** The buyer gets one private reply (F16) with the product, size, quantity, live price, delivery charge, total, and **Confirm / Edit / Cancel** buttons, and the hold time: "We are holding it for you for 30 minutes." Once the buyer replies, the normal order steps take over (F10), which collect the address and payment.
8. **Public reply (optional).** A short reply such as "Booked, Rafiq Vaiya! Please check your inbox." The number of public replies per minute is limited (default: 10), and the wording varies, so the Page does not look like spam. When the limit is reached, only the private reply is sent.
9. **Waitlist and hold expiry.** If a hold runs out, or a buyer cancels, the stock goes to the next buyer on the waitlist, who receives the offer privately. A reminder goes to the buyer halfway through the hold time.
10. **After the live:** the owner gets a **summary** (F15): claims, confirmed orders, expired holds, waitlist, sales by product, sales by minute, and unanswered questions. Confirmed orders are written to the Orders sheet with a "Live Session" tag (F38). Confirmation calls (F13) follow the owner's call rule. The owner can **book couriers for all confirmed live orders in one action** (F14).

**Rules**
- **Stock is locked by code.** The AI never decides stock, prices or reservations. Only the live session's products, prices and limits are used.
- Only comments written **during the live session** (plus a short grace period) count.
- A buyer who comments twice on the same product within 20 seconds ("M" and then "2 pcs") has the two comments merged into one claim. Repeating "nibo" does not double the quantity.
- **Protection against trolls and fake orders:** customers with a history of fake orders or on the owner's block list cannot claim. The owner can also require advance payment from first-time buyers, and set a limit for claims per customer for each live.
- Private replies must follow the platform's rules. For Facebook, the rules for private replies to live comments are checked before launch. For Instagram, private replies to live comments work only while the live broadcast is on. Every message passes the Policy Engine (F31).
- Phone numbers and addresses are collected only in the private chat, never in public comments.
- Style, greeting and respectful wording (F29) apply to live replies.
- Target: each comment is processed within 3 seconds.

**If something goes wrong**
- **Comments stop arriving:** the Live Control screen shows a warning. The system reads the live video's comments directly to catch up, in order, and the claims are processed in comment-time order.
- **A private reply cannot be sent** (for example, the buyer blocked the Page): the claim stays pending, the host sees "message failed", and a short public reply asks the buyer to message the Page.
- **The database or timer service is down:** claims are paused and the host sees a clear warning, so the host can sell manually. The comment list can be exported afterwards.

**Example**

> **Host:** shows the Black Polo and taps "Now showing: Black Polo (850 taka, 20 in stock for the live)".
> **Rafiq (comment):** "M 2 pcs"
> **Tania (comment):** "nibo L"
> **System:** Both claims are reserved in comment-time order. Stock left: 17.
> **Public reply:** "Booked, Rafiq Vaiya! Please check your inbox."
> **Rafiq (private chat):** receives "Black Polo, size M, 2 pieces, 1,700 taka, delivery 80 taka, total 1,780 taka. We are holding it for 30 minutes. [Confirm] [Edit] [Cancel]". He taps Confirm and gives his address, and the order is saved.
> **After the live:** "42 claims, 31 confirmed, 6 expired, 5 waitlisted. Total 38,400 taka."

---

## F47 After-Sales Engagement (Phase 4, Phase 5 for more channels)

**Purpose:** Keep the customer after the parcel arrives: confirm delivery, find problems early, collect ratings and honest reviews, bring customers back to reorder, and grow through referrals.

**Trigger:** An order's status becomes **Delivered** (from the courier tracking, F14, or marked by the owner).

**How it works**
1. **Consent first.** At order time the agent asks once: "May we message you about your delivery and offers?" The answer is saved **for that channel** (F33).
2. **Delivery check-in** (default: 1 day after delivery): "Did you receive your Black Polo? Is everything fine?" with buttons **All good** and **There is a problem**.
3. **Problem path.** If the customer presses "There is a problem", the agent asks what is wrong (damaged, wrong item, late, other) and for a photo. It creates a **Hot Board** case (F45) at Level 3 or higher, and a human takes over (F22). No more after-sales messages are sent to this customer.
4. **Rating.** If all is good, the agent asks for a rating from 1 to 5. A rating of 3 or below is treated like a problem: the agent says sorry, asks what went wrong, and creates a Hot Board case.
5. **Review and testimonial.** For a rating of 4 or 5, the agent asks for a short honest review, and for **permission** to share it (and an optional photo) on the Page or website. Permission is saved with the review. Only a review that the customer **allowed** and the **owner approved** can be used in public, or in a reply to another customer who is hesitating. The agent never writes or changes a review.
6. **Reorder reminders.** For products that run out, the owner sets "reorder after N days" (for example, 30 days for face cream). At that time the customer gets a reminder with a one-tap reorder: "Same address as last time?" (F04). A customer gets at most one reminder for each product in each cycle, and no more after two ignored reminders.
7. **Referral codes and loyalty rewards.** A happy customer receives a personal **referral code**. The friend gets a discount, and the referrer gets a reward after the friend's first **delivered** order. The owner can also set simple loyalty rules, such as "every 5th order gets free delivery". Codes are created and checked by code (the order engine applies them), within the owner's limits (F10).
8. **Reports.** The dashboard shows ratings by product, courier and area, the delivery confirmation rate, testimonials collected, reorders from reminders, and referral results (F26). Ratings give the pilot a real **customer satisfaction** measure.

**Default timing** (the owner can change it)

| When | What |
|---|---|
| 1 day after delivery | Delivery check-in and rating request |
| 3 days after delivery | Review and testimonial request, only after a good rating |
| After a good rating | Referral code |
| Reorder day for the product | Reorder reminder |

**Rules**
- **Platform rules and consent.** These messages are proactive, so they pass the Policy Engine (F31). They are sent only if the channel allows it (the reply window, an approved template or another allowed route) and the customer agreed on that channel. If no route is allowed, the message is not sent and is not moved to another channel without consent there.
- **At most one after-sales message every 7 days** for each customer (default), no messages in quiet hours, and none after the customer says "stop".
- **Nothing is sent** if the order was cancelled or returned, if the customer had a hot conversation in the last 7 days (F45), or if a case is still open.
- **Honest feedback.** The agent asks for honest feedback. It never rewards only good ratings, and never asks the customer to change a rating.
- **Referral abuse protection:** one use for each customer, no self-referral (matching phone or address), the reward only after a delivered order that was not returned, an expiry date, and a total budget set by the owner.
- Style, greeting and respectful wording (F29) apply to every message.

**If something goes wrong:** If a message cannot be sent, it is logged and not retried outside the rules. If a rating or review cannot be saved, the customer is thanked and the owner is alerted.

**Example**

> **Day 1, agent:** "Assalamu Alaikum Rafiq Vaiya! Did you receive your Black Polo? Is everything fine? [All good] [There is a problem]"
> **Rafiq:** taps All good.
> **Agent:** "Great! How would you rate it, from 1 to 5?" **Rafiq:** "5".
> **Agent:** "Thank you! May we share a short review from you on our Page? [Yes] [No]"
> **Later:** "Your Face Cream may be running out. Would you like to reorder it? Same address as last time?"
> **Dashboard:** the average rating of the Black Polo is 4.6, and 2 reorders came from reminders this week.

---

[← Features: Orders and Fulfilment](05_Features_Orders_and_Fulfilment.md) | [Index](00_README.md) | [Features: Safety, Handoff and Reliability →](07_Features_Safety_Handoff_and_Reliability.md)
