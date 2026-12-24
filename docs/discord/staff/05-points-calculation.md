# How points are calculated

The numbers come from the **Point Rules** and **Learner Caps** tabs of the sheet (values below are the current ones). Change them there; the bot uses the new values within 10 minutes.

## Loot → PvM points
• 1 PvM point per 1m GP. Rounded to the nearest million: 2.49m → 2, 2.5m → 3, under 0.5m → 0.
• **Drop receiver**: the item's sold price, **max 200** per item.
• **Each split member**: the split per member, **max 30**.
• The cap follows whoever received the drop, not who posted it.
• One item per submission. The loot must be split between 2 or more clan members: solo, FFA and splits with non-members don't count.
• Someone listed as receiver and split member counts once, as receiver. The submitter is **not** added automatically on loot.
• Example: sold 84.6m, split 21.2m between 4 members → receiver 85, the three others 21 each.

## Kits and dusts → Community points
• **25** Community points for **every raid member**: the receiver plus the members present. The submitter is always included.
• Counts for CoX, ToB and ToA kits/dusts (the ToA "once per log slot" rule isn't checked by the bot).

## Combat achievements → Community points
• Per member present: **Elite 4**, **Master 5**, **GM 6**. The submitter is always included.
• Kill-count tasks give nothing and are denied automatically.

## Learners → Community points
• **5** Community points per raid taught, **per teacher**. Raids = end kc − start kc.
• Several learners in the same raids don't multiply the points.
• Teachers are the people in "Who is teaching?" plus the submitter (unless the submitter is the learner). If "Name of learner(s)" is empty or "me", the submitter is the learner.
• Raids only count until the learner reaches the cap:

• ToA: 20 kc
• CoX: 20 kc
• ToB: 50 kc
• TFA (The Fractured Archive): 25 kc
• CM CoX: 10 kc
• HM ToB: 10 kc

Example: ToB from 45 to 55 kc → only 45→50 counts → 5 raids → 25 points per teacher.

## Who gets points
• Only members with status **active** or **trial** in the sheet.
• People can be named with a Discord mention, `me`, or their in-game name (current or old name, or Discord name), separated by commas, new lines, "and" or "&".

## Where the points end up
• Each approval adds one row per person to **Point Submissions** (date, member, PvM/Community, amount, category, summary, link to the post, Staff member).
• Every Monday (weekly check), rows older than **30 days** (`history_days`) are added to the member's merged total in **Points** and removed from Point Submissions. Totals don't change by this.
• **Points** shows each member's PvM and Community total and the rank their points qualify for.

## Bonus points and removals by Staff
• `{STAFF_COMMAND} points add` and `{STAFF_COMMAND} points remove`: choose the member (name pop-up), PvM or Community, the amount and the reason.
• The bot adds a row to **Point Submissions** (category `bonus` or `removal`; a removal is a negative amount), shows you the new total and posts a notice in **Staff notifications**.

## Points the bot doesn't calculate
Other events (Bingo, rallies) have no form: give their points with `{STAFF_COMMAND} points add`. Skill of the Week and Boss of the Week are calculated by the bot; see their own post.
