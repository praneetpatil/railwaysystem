# RailSeat User Manual

RailSeat is a train ticket booking website. You search for a train, choose your seats on a live seat
map, pay, and get an e-ticket. This manual has two parts:

- **Part A: Passengers** (sections 1 to 10)
- **Part B: Admin and Operations staff** (sections 11 to 15)

> Opening the site: use the address your administrator gave you. On a development computer it is
> `http://localhost:5173` (or `5174`).

---

# Part A: Passengers

## 1. Create an account and sign in

1. Click **Register** and fill in:
   - **Full name** (2 to 100 characters)
   - **Email** (this is your login name)
   - **Mobile number**: 10 digits, starting with 6, 7, 8 or 9
   - **Password**: at least 8 characters, with at least one letter and one digit
   - **Gender**
   - **Date of birth**, **ID type** and **ID number** are optional
2. Click **Register**. You can now sign in with your email and password.
3. Click **Log in**, enter your email and password.

If you make too many wrong attempts in a minute, wait a little and try again. Your session renews
itself while you use the site. If it cannot, you are taken back to the login page.

**ID number formats** (when you give one): Aadhaar 12 digits; PAN like `ABCDE1234F`; passport like
`A1234567`; Voter ID and driving licence 6 to 20 letters or digits.

## 2. Search for trains

1. On the home page (or **Search**), fill in:
   - **From** and **To** stations (type a name or code; use the swap button to reverse them)
   - **Date** of journey
   - **Class** (for example SL, 3A, 2A, CC)
   - **Quota** (General is the default)
2. Click **Search trains**. Your recent searches are listed below the form for quick reuse.
3. Narrow the list with the filters: **Departure time**, **Class**, **Train type**, and
   **Only available**. Click **Clear filters** to reset.

Each train card shows timings, the classes and the number of available seats or the RAC / waitlist
position you would get.

**Tatkal quotas** open only a fixed number of days before travel at a fixed time (IST). Before that,
the quota rejects your request.

## 3. Choose your seats

1. Pick a train and class from the results. The **Choose your seats** page opens.
2. Set the number of **Passengers** with the **+** and **−** buttons (maximum 6 per booking).
3. Select a coach under **Coaches**. The seat map shows each berth with a colour and a legend:
   available, held by someone else, booked, blocked, and your own selection.
4. Click berths to select exactly as many as you have passengers. Or click
   **Auto-allocate for me** and the system picks the best berths, using your berth preferences
   and keeping your group together where possible.

The seat map is **live**. When someone else holds or books a berth, it changes on your screen within
about a second. If the connection drops, the map shows **Offline** and updates again when it
returns.

Berths are free for your journey only if they are free on every leg between your two stations, so a
berth that looks taken in the full-route view can still be free for a shorter trip.

If someone takes a berth just before you, the site tells you the seat was taken and refreshes the
map. Choose another berth.

## 4. Enter passenger details

After you confirm your seats, they are **held for you for 10 minutes** (a countdown is shown beside
the fare summary). Fill in each passenger:

| Field | Rules |
|---|---|
| Name | 2 to 60 letters (spaces, dots, apostrophes and hyphens are allowed) |
| Age | 5 to 125 years |
| Gender | Male, Female or Transgender |
| Berth preference | No preference, Lower, Middle, Upper, Side lower, Side upper, Window seat, Aisle seat |
| Concession | None, Senior citizen, Student or Divyang |

Tick **Save these passengers as frequent travellers on this device** to reuse them later. Use
**Saved travellers** to fill a row quickly. Saved travellers stay in your own browser only.

Check the **fare summary**, then continue to payment.

## 5. Pay

1. On the **Payment** page choose a payment method (UPI, card, net banking or wallet).
2. Complete the payment in the secure payment window.
3. When payment succeeds your booking is confirmed and your **PNR** (booking number) appears with
   your e-ticket. You also receive an e-mail and an SMS.

**Test mode.** If the site shows a **Test payment** box with **Simulate success** and
**Simulate failure**, the system is in demonstration mode and no money moves.

If the countdown reaches zero you see **Time is up**: the berths are released. Click **Search again**
and start over. If a payment fails, your seats are released and you see **Payment failed**.
If money was taken but the booking could not be completed, the system retries automatically within
about a minute, or refunds you.

Please do not refresh or pay twice while the confirmation is pending.

## 6. When no confirmed seat is left: RAC and waitlist

If there are not enough confirmed berths, the site offers **Choose another class or date** or
**RAC / waitlist booking**.

- **CNF**: confirmed with a berth.
- **RAC** (Reservation Against Cancellation): you can travel, and two RAC passengers share one side
  lower berth until one is promoted.
- **WL** (Waitlisted): not confirmed yet. A waitlisted ticket that is still waitlisted when the chart
  is prepared is cancelled and you are refunded in full.

Positions are served in order of booking. When other passengers cancel, you are promoted
automatically (waitlist to RAC to confirmed) and you receive a notification and an e-mail.
Berth preference is not available for RAC / waitlist tickets.

## 7. My bookings and your e-ticket

Click **My bookings** to see your tickets. Use the filters (for example Upcoming) to switch between
upcoming and past journeys. Click a booking to open its **e-ticket**: train, date, stations, PNR,
and a table with each passenger's name, age and sex, berth and status.

Click **Download PDF** (ticket.pdf) to save the e-ticket with its QR code. If the PDF shows a
"service unavailable" message, the PDF feature is not installed on the server. The on-screen ticket
is still valid.

## 8. PNR status

Click **PNR** and enter your PNR number to see each passenger's **booking status** (when booked) and
**current status** (now). You do not need to be signed in. The page limits how often you can look up
PNRs.

## 9. Cancel a ticket

1. Open the booking and click **Cancel tickets**.
2. Choose which passengers to cancel, and confirm. The refund amount is shown before you confirm.
3. The refund goes back to your original payment method. It may take a few minutes to start.

**Cancellation charges** (per passenger):

| Situation | Charge |
|---|---|
| Waitlist or RAC ticket | Rs 60 (never more than the fare) |
| Confirmed, more than 48 hours before departure | Flat charge only |
| Confirmed, 12 to 48 hours before | Greater of 25 % of the fare or the flat charge |
| Confirmed, 4 to 12 hours before | Greater of 50 % of the fare or the flat charge |
| Confirmed, less than 4 hours before or after departure | No refund |
| Tatkal quotas (confirmed) | No refund |
| Waitlist removed at charting | No charge, full refund |

Flat charge by class: 1A and EC Rs 240; 2A Rs 200; 3A, CC and 3E Rs 180; SL Rs 120; 2S Rs 60.
Cancelling frees seats for waitlisted passengers.

## 10. Your account

Open **Account** to change your name, mobile number, gender, date of birth and ID details, or to
change your password (enter your current password, then the new one twice). Sign out when using a
shared computer.

### Passenger troubleshooting

| Problem | What to do |
|---|---|
| "Request failed (500)" at login | The service is temporarily down. Try again in a few minutes and tell the administrator if it continues |
| Seat was taken | Someone booked it first. Choose another berth |
| Hold expired | Search again; you have 10 minutes per hold |
| Map says Offline | Check your internet connection; the map reconnects by itself |
| No search results | Try another date or class, or remove filters |
| Forgot password | Contact the administrator |

---

# Part B: Admin and Operations staff

Staff sign in on the same login page. **Admin** accounts can change settings; **Ops** accounts can
view everything but not change it. Open the **Admin** area from the menu (address `/admin`).

## 11. Runs and seats

**Runs & Seats** lists every dated departure of every train. Filter by **Status** and **Journey date**.
Statuses: Scheduled, Open (bookable), Charted, Departed, Cancelled.

- Runs open automatically when their booking window starts. An admin can also open a run by hand.
- Click a run to see its coaches and the seat map for each coach.
- **Block or unblock berths (admin only):** select berths, give a **Reason**, and confirm. Blocked
  berths cannot be booked, for example for maintenance or reserved quota.

## 12. Concurrency strategy (admin only)

**Concurrency strategy** controls how the system prevents two people from taking the same berth.

- **Strategy:** Global, Fine-grained (recommended), Pessimistic 2PL or Optimistic.
- **Isolation level:** Read committed, Repeatable read or Serializable.

Click **Apply changes** and confirm **Switch concurrency strategy?** The change affects new
bookings at once. Use Fine-grained with Read committed for normal operation; the other
combinations are for experiments and comparison.

## 13. Metrics

**Metrics** shows live charts: request rate and latency, holds, bookings, aborts, waitlist size and
system health. Use it to see load and spot slowdowns. Grafana (a separate dashboard, usually
port 3000) gives deeper history.

## 14. Alerts, deadlocks and invariants

- **Alerts**: system warnings (high latency, deadlocks, stuck holds, growing waitlist, data
  problems). Tick **Only unacknowledged alerts** to focus, and acknowledge an alert once you have
  dealt with it. "Everything is quiet" means no open alerts.
- **Deadlocks**: a record of every deadlock between competing bookings, with the transactions
  involved. A few are normal under heavy load; a steady stream means the strategy should be changed.
- **Invariants**: automatic checks that the data is correct, for example that no berth is sold twice.
  The correct value is always **zero violations**. Use **Run now** to check immediately.
  A violation, especially **DOUBLE_BOOKING**, is serious: record the details and call the technical
  team.

## 15. Daily checklist for operators

1. Alerts page is empty or every alert is acknowledged.
2. Invariants page shows no violations.
3. Metrics look normal (no sustained latency or deadlock spikes).
4. Today's and tomorrow's runs are **Open**.
5. The background workers are running (tickets, hold expiry and promotion depend on them). If
   tickets are not e-mailed or waitlists do not move, tell the technical team.

## Appendix: demo accounts (development only)

| Role | Email | Password |
|---|---|---|
| Passenger | p1@rail.test | Pass@123 |
| Admin | admin@rail.test | Admin@123 |
| Ops | ops@rail.test | Ops@12345 |

These are for demonstration. Remove them before real use.

## Appendix: terms

| Term | Meaning |
|---|---|
| PNR | The booking number printed on your ticket |
| CNF | Confirmed |
| RAC | Reservation Against Cancellation: you can travel, sharing a berth |
| WL | Waitlisted: not yet confirmed |
| Hold | Seats reserved for you for 10 minutes while you pay |
| Quota | A category of seats, for example General or Tatkal |
| Chart | The final passenger list prepared before departure |
