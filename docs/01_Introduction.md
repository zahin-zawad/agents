*AI Sales and Order Assistant for Social Media Businesses · Project Documentation v8*

# 1. Introduction

## 1.1 Problem Statement

Many small businesses in Bangladesh sell through social media, mainly Facebook Pages and Messenger (a model commonly called F-commerce), and increasingly through Instagram and WhatsApp. They also reach customers on X and LinkedIn. Business owners face the same challenges on every platform:

- Customers ask the same questions repeatedly, such as price, stock, delivery and payment.
- Replies are slow or missing outside working hours, so customers move to other sellers.
- Orders are collected manually in chats and notebooks, which leads to mistakes.
- Fake or unconfirmed orders cause failed deliveries and wasted courier costs.
- Customers who leave because of a high price or delivery charge are never followed up.
- Owners have no clear data about what customers ask, what sells, and why sales are lost.
- Messages arrive on many platforms, so owners must check several inboxes and often miss customers.
- Sellers who sell during live videos must read hundreds of comments by hand, so orders are missed or the same item is sold twice.
- After delivery, customers are rarely followed up, so reviews, repeat orders and early problems are missed.

## 1.2 Proposed Solution

An AI-powered sales and order assistant that works on Facebook, Instagram, WhatsApp, X and LinkedIn from **one platform and one dashboard**. It works as a digital sales representative that is available 24/7 and uses only the shop's real data. In simple terms, the system does the following:

| Area | What the system does |
|---|---|
| Understands customers | Reads messages in Bangla, English and Banglish, and interprets voice messages, images and documents |
| Answers with real data | Gives price, stock and policy answers taken from the shop's database and knowledge base, never from AI guessing |
| Handles the whole order | Takes the order, calculates the delivery charge, handles payment, confirms by phone call, books the courier and notifies the owner |
| Brings customers back | Replies to comments and moves them to Messenger, follows up on abandoned orders and restocks, and alerts customers when a price offer or free delivery removes the reason they left |
| Stays safe | Hands the chat to a human when things go wrong, and logs everything |
| Sells during live videos | Turns live-video comments such as "M 2 pcs" into reserved orders in real time, first come first served, and moves each buyer to a private chat to complete the order |
| Keeps customers after delivery | Checks that the parcel arrived, asks for a rating and honest review, reminds customers to reorder, and offers referral rewards |
| Lets customers finish | Waits a few seconds when a customer writes in several short messages, then sends one reply to everything |
| Notices angry customers | Measures how upset a customer is (conversation temperature), and lists hot conversations on the dashboard for the owner or a manager to handle |
| Gives visibility | Shows the owner analytics and tracks response time, AI cost per conversation and failure rate |
| Works on every channel | The same agent answers on Facebook, Instagram, WhatsApp, X and LinkedIn. The owner connects the channels and controls everything from one dashboard, with one inbox for all conversations. A single Universal Social Adapter connects every platform, so adding a new platform needs only a configuration profile, not new code |
| Works with Google | Reads the shop's products, prices and stock from Google Sheets, and its policies and style guide from Google Docs. Uses product images and catalogs from Google Drive. Writes orders and reports back to Google Sheets |

Every feature is defined step by step in documents 04 to 19. The adapter and its channel profiles are defined in document 11. The complete list is in [03_Feature_Index.md](03_Feature_Index.md).

## 1.3 Who Uses the System

| Person | Role | What they do with the system |
|---|---|---|
| **Customer** | Buys from the shop | Chats or comments on any connected channel (Messenger, Instagram, WhatsApp, X or LinkedIn), sends voice, photos and receipts, answers the confirmation call |
| **Shop Owner** | Owns the shop's social media accounts | Connects the channels, sets up products, prices, delivery rules, offers and policies from one dashboard; receives notifications; views analytics |
| **Shop Staff (human agent)** | Works for the owner | Takes over chats when the agent hands over; verifies payments; handles special cases |
| **System Administrator** | The developer (Zahin Zawad) | Deploys, monitors and maintains the system |

## 1.4 Goals

| Goal | Description |
|---|---|
| Fast replies | Reply to customers within seconds, 24/7 |
| Accurate data | Prices and stock always come from the database, never from AI guessing |
| More orders | Capture orders automatically from chats, calls and comments |
| Fewer bad orders | Confirm orders by chat and phone call to reduce fake orders and returns |
| Recover lost sales | Bring back customers who left because of price or delivery charge |
| Reliability | Handle errors, duplicates and failures safely |
| Real impact | Test with real sellers and measure the results |

## 1.5 Scope

**In scope**
- Messaging and comments on Facebook, Instagram, WhatsApp (messages), X and LinkedIn, using each platform's official API and following its rules (see documents 12 to 17).
- One dashboard and one inbox for all channels.
- **One Universal Social Adapter** for all platforms. Platform differences live in channel profiles, not in code (see document 11).
- Google integration: Google Sheets, Docs and Drive for shop data, and Gmail and Google Chat for notifications (see documents 18 and 19).
- Product questions, order taking, delivery charge, payment handling, confirmation calls and courier booking.
- Sales follow-ups, owner notifications, owner setup and analytics.

**Out of scope (for this internship)**
- Other channels such as Telegram, TikTok or email are not built now, but can be added later by writing a new channel profile (see document 11).
- Other Google services such as Calendar, Forms and Meet (possible future additions).
- Unofficial access to any platform (scraping, browser bots or unofficial APIs). These break platform terms and risk the shop's accounts.
- A full online store, accounting or purchasing system.
- Automatic refunds and returns processing.
- Holding or processing customer money. The system only records and checks payments.

**Assumptions and dependencies**
- The shop has a Facebook Page with Messenger enabled.
- The owner can provide the product list, prices, delivery rules and policies.
- A courier merchant account (for example Pathao, Steadfast or RedX) is available.
- The Meta app must pass Meta's review for the required messaging permissions before it can serve real customers. During development, it is tested with Page admins and testers.
- A voice call provider that supports Bangla must be selected for the calling agent.
- **Instagram:** a professional account linked to the Facebook Page.
- **WhatsApp:** a business phone number registered on the WhatsApp Business Platform, with message templates approved by Meta.
- **X:** a developer account with purchased API credits and a spending limit.
- **LinkedIn:** a Company Page and approved access to LinkedIn's APIs. Messaging access on LinkedIn depends on LinkedIn's approval (see document 17).
- **Google:** a Google account (personal or Workspace) that owns or can share the shop's Sheets, Docs and Drive folders. For use by many shops, Google must approve the app's access. During the pilot, files are shared with the system's service account instead.

---

[Index](00_README.md) | [System Overview →](02_System_Overview.md)
