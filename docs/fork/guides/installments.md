# Purchases paid in installments

How to follow a purchase split into installments through its whole life with what Securo already has (findings of
issue #10, F-007). Example throughout: "Synthetic Laptop", 10 monthly parcels of 150.00 on a card, the first on
12 September.

## The series

- **Create**: in the new transaction dialog tick "Repeat as installments", give the parcel amount (150.00), the
  number of installments (10) and the frequency. The first parcel takes the status in the form; the others are
  created pending. Over REST: `POST /api/transactions/installments`.
- **See it**: each parcel is its own row with an `n/N` badge; the badge's tooltip gives the count and total
  ("10 charges totaling 1500"). Click the badge, or "See all 10 installments" under the title of a parcel's edit
  dialog, to list every parcel of the purchase whatever their dates: number, date, status and amount, with the
  posted and pending totals (issue #26). Click a parcel in that list to open it. Over REST and MCP,
  `installments_of=<any parcel id>` on the transaction list does the same.
- **Edit the remaining parcels**: open the first parcel not paid yet, change it, and choose "This and future". A
  later parcel already posted (paid ahead) keeps its amount and its split across categories (Q25); its
  description, category, payee, notes, type and account still follow. "All installments" changes every parcel,
  paid ones included. A change of status alone never asks and touches only that parcel.
- **Confirm one payment**: open the parcel, set Status to Posted and save: the parcel keeps its own date. The "Mark
  as posted today" check icon in the Transactions list also posts it but moves its date to today, so a parcel
  due 12 October confirmed on 29 November ends up dated 29 November (on a card, on another bill). Use it only for
  a payment that really happened today.
- **A purchase entered late**: the parcels before today are created pending too (entered on 29 November, the
  October and November parcels are pending). Confirm each one as above; there is no bulk status action.
- The "Unpaid" badge is a separate, personal mark ("the money has already left or entered the account") that
  changes no total; a new parcel starts unpaid even when it is posted.

## Cancelling and paying off early

- **Cancel the rest**: open the first parcel to cancel and delete it with "This and future". The Transactions page,
  the account page and the dashboard all ask which installments to delete (This one, This and future, All
  installments).
- "This and future" and "All installments" delete only the parcels still to come: pending, dated after today and
  not marked paid (issue #44, the same rule as the assistant's cancellation). A posted parcel, one marked paid
  (paid early), or a pending one dated today or earlier (it may already be on a bill) stays, also when it is the
  one clicked; "This one" still deletes any single parcel. Example: 5 x 100.00, parcels 1 and 2 posted, parcel 4
  paid early; "This and future" from parcel 3 deletes 3 and 5, and the parcels left read 1/4, 2/4 and 4/4,
  totaling 300.00. When nothing in the range is still to come the delete is refused and nothing changes.
- When a parcel of the chosen range stays, a second dialog lists what is deleted and what stays (with the reason)
  and asks again ("Delete 2"); when none stays, the delete runs at once, as before. The message after it says how
  many installments were deleted.
- After a delete (one parcel, a scope, several selected rows, or the other side of a transfer that was a parcel)
  the parcels left store the highest parcel number left as the count and the sum of the parcels left as the total
  (Q26). Parcels are never renumbered:
  - cancelled from parcel 8: badges 1/7 to 7/7, "7 charges totaling 1050";
  - parcel 2 deleted alone first: the count stays 10 while parcel 10 is there; after cancelling from parcel 8 the
    six rows left read up to 7/7, "7 charges totaling 900" (860 if parcels 4 to 7 had been changed to 140);
  - the last parcel deleted alone: the count drops to 9.
  A series that held a parcel the bank synchronized keeps the bank's count and total, also when that parcel is
  the one deleted.
- **A returned purchase** (the merchant refunds the paid parcels and cancels the rest): record each refund as a
  credit on the same account and in the purchase's category, then cancel the pending parcels. Example: 4 parcels,
  75.04 and 75.03 paid, 74.90 and 74.90 pending. Two credits (150.07) and the two pending parcels cancelled
  (149.80) leave "2 charges totaling 150.07" and a net cost of 0.00; nothing of the purchase is projected any more.
- **Pay off early** (issue #27): open the first parcel still to come (pending, dated after today) and click "Pay off
  remaining" (the hand with coins in the dialog's footer). The dialog shows the payment date (today) and the
  amount paid, by default that parcel plus the ones after it; enter less for a discount. It lists the parcels
  removed and, with the reason, any that stay (marked paid, or dated today or earlier). "Pay off" posts the parcel
  on that date with that amount and removes the others. Example on 5 x 100.00, parcel 2 due next month, paid off
  with 350.00: "Installments 2 to 5 add up to 400.00", then the series reads 2/2, "2 charges totaling 450.00", and
  parcel 1 does not change. The action is not offered on a parcel dated today or earlier (it may already be on a
  bill: pay off from the next one), on a posted or paid parcel, or on a purchase from a bank. A split with a group
  or across categories follows the amount paid. The assistant does the same with `propose_pay_off_installments`.

## Imported and synchronized parcels

- CSV, OFX, QIF and CAMT imports store no installment data: a marker such as "PARC 03/10" stays in the
  description and the row is an ordinary transaction. Rows brought over by the migration keep the number only as a
  note line (`Parcela (...): 3/10`). Nothing converts them on its own.
- **Recognize installments** (issue #28), on the Import page beside the title, lists purchases found in those
  markers: "PARC 03/10", "PARC03/10", "Parcela 2 de 6", "Parcela 2/6" and the migration's note line. A bare
  "3/10" is not read: "01/26" is as often a reference month as a parcel. Rows of one account, one purchase text
  (without the marker), one count, type and currency, about a month apart per parcel and with amounts within 5% (at
  least 1.00), make one purchase. Each shows apart:
  - **Original count**: the count the export names (10);
  - **Recorded**: the parcels in Securo and what they add up to (3 parcels, 3 to 5, 135.00), and which earlier
    ones are not in Securo (1 and 2);
  - **After the last recorded**: the parcels after it and what they add up to at its amount (5 parcels after 5/10,
    225.00), with the month the last one is expected; when that month has passed it says the rest may be paid
    already and not imported;
  - **Purchase total**: the recorded parcels plus the missing ones at the last parcel's amount (450.00, marked
    estimated when parcels are missing).
- **Apply** asks once more, then sets the parcel number, the count, the total and a series id on exactly those rows.
  Their description, amount, date, status and notes never change, and no row is created. The rows then show the
  `n/N` badge and take "This and future" and "All installments" like a series made in Securo (a delete with a scope
  keeps posted parcels, issue #44). A recognized series keeps the count and total it was given, as a bank's does:
  deleting a parcel or editing an amount does not shrink them to the rows recorded. "Recognized here" lists each
  one with its total and what comes after its last parcel; **Undo** clears what Apply set, and the rows show in the
  list again (the record of the series stays in the database, marked undone, as its trace). A purchase paid off
  after it was recognized can no longer be undone: the list says so.
- **Combine** (issue #86): a parcel at another amount (a fee on the first parcel, a payoff lump in the export) is
  more than 5% away from the others, so the purchase is listed in parts. Each card then says the other parts'
  parcels may belong to this purchase and offers **Combine** (all the parts that fit, in one); it asks once more and
  makes the rows one series measured from all of them. Example: 1/10 at 110.00 and 2 to 10 at 100.00 combine into one purchase of 10, 1,010.00, nothing
  after the last. Only parts of the same account, purchase text, count, type and currency, with different parcel
  numbers about a month apart, are offered; two purchases with a parcel number in common are never combined. A
  parcel not in Securo is estimated at the regular amount (1 to 3 at 100.00 and a 700.00 lump at 4/10: 1,600.00);
  if the lump settled the rest, the real total is lower, so check it before you confirm. Combine joins parts still in
  the list: if you already applied one part, Undo it first, then Combine.
- Paying off a recognized purchase ("Pay off remaining") ends it at the parcel paid; its total is the parcels before
  it, never-imported ones included at the amount recognition estimated, plus the amount paid (3 to 6 of 10 at 45.00,
  paid off at 5/10 for 80.00: 5/5, 260.00).
- **The next statement**: importing "PARC 06/10" after 3 to 5 were recognized shows it as joining that purchase;
  Apply adds it to the same series (one purchase, 4 parcels recorded). A row repeating a parcel the series already
  has, within 20 days of it, is shown and cannot be applied. The same store, count and amount bought again later
  (its 1/6 more than 20 days after the first purchase's 1/6) is another purchase: it is listed on its own and applied
  as a series of its own, in either order.
- Never listed: rows already in a series or with a parcel number, rows from a bank connection, transfers, credits (a
  refund that names its parcel, "PARC 03/10" for 20.00, is a refund, not a purchase) and rows without a marker. A purchase that repeats a parcel already in Securo (same account, count, number and amount
  within 20 days, for example a bank's) is shown with that parcel and cannot be applied, so nothing is counted
  twice. Two purchases in the list with the same parcels at the same amounts (one file imported twice) are flagged;
  once one is applied, the other is refused. An assistant uses `propose_recognize_installments`: the same list,
  then one purchase at a time with its `transaction_ids` and `estimated_total`, `combine: true` with a candidate's
  `combine_with` ids, or `undo_series_id`.
- **Paid off early, settled, stopped (#121)**: a recognized purchase can carry the total you give ("Purchase total"): the
  remaining is that total less the payments recorded, never below zero (160 paid as 40, 40 and 80 leaves 0). The list
  only offers the total it suggests when a payment is larger than the others; it never applies it. Parts paid from
  another account combine with "Combine across accounts" and keep their own account. "Mark as settled" stops the
  forecast projecting more parcels of the purchase; pending future parcels of a settled or paid-up purchase are listed
  and are cancelled only when you confirm them, posted ones never. A detected payment that is wrong can be stopped on
  its own ("Stop projecting this"), without turning detection off. Assistants: `propose_settle_installments`,
  `propose_stop_detected_payment`, and `purchase_total` and `cross_account` on `propose_recognize_installments`.
- Parcels from a bank connection (Pluggy) carry the bank's number, count, total and purchase date but no series
  id, so the screens edit and delete them one at a time (over REST `apply_to` still finds the siblings by account,
  purchase date and count; a delete with a scope finds nothing still to come, since a synchronized row arrives marked paid, so it is refused and removes nothing). Their amount and date belong to the bank. Upstream issue #633 tracks the screen side.

## Projections and the assistant

- Parcels are ordinary rows, so every projection counts them by the rules in `docs/fork/PROJECTIONS.md`: on their
  own date, a pending parcel dated today or earlier from tomorrow, the Cash Flow report on the bill date. A manual
  card's available credit already holds the parcels still to come.
- An assistant connected through MCP deletes a transaction with `propose_delete_transaction` and cancels pending
  parcels with `propose_cancel_installments` (issue #33), each previewed first and applied only after the user
  confirms. The cancellation takes only parcels still to come: pending, dated after today and not marked paid
  (from one parcel on, or the ones named). A posted parcel, or a pending one dated today or earlier (it may already
  be on a bill), stays; there is no "all installments" scope. A parcel that is a transfer leg, pays an invoice,
  matches a recurring bill or came from a bank is deleted on its own instead, where the preview says what else
  changes.
- The assistant also lists a purchase's parcels (`list_transactions` with `installments_of`) and, previewed first,
  creates a purchase in installments (`propose_create_installments`), edits it with the screen's scopes
  (`propose_update_installments`: this, this and future, all; a posted later parcel keeps its amount) and confirms a
  pending parcel today (`propose_post_installment`) (issue #26).
