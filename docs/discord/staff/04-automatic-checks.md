# Point submissions: automatic checks and denials

The bot checks every post in the submission channels. There are three possible outcomes: it asks the member to fix something, it denies automatically, or it sends the submission to Staff with notes.

## Ignored posts
Chat messages and screenshots posted on their own are not submissions; the bot ignores them. A post counts as a submission when it contains at least two fields of a form.

## Small mistakes are allowed
Capitals, extra or missing spaces, bold or other markdown, a dash or `=` instead of the colon, and a slightly mistyped label (e.g. `Boss atended:` or `Kit/Dust Aquired:`) are all read correctly. What counts is that every field of the template is there.

## 1. "Fix your post" (early stop)
Nothing goes to Staff. The bot writes what's wrong in a thread under the post, starting with ❗. When the member **edits** the post, the bot checks it again; once it's right the message changes to "✅ Fixed: sent to Staff for review."

The bot stops when:
• the submitter isn't registered as a clan member
• a required field is empty
• the drop receiver or teacher can't be found among the clan members, or isn't active
• the sold price or split can't be read (allowed: `84.6m`, `84600k`, `84,600,000`, `1.2b`)
• loot has no split members (loot must be split between 2 or more clan members)
• the CA tier isn't Elite, Master or GM
• the learner raid isn't ToA, CoX, ToB, TFA, CM CoX or HM ToB, the kill counts can't be read, or the learner was already at the cap
• none of the people in the submission is an active member

Edits only count while that ❗ message is open. Edits after the submission reached Staff are ignored, except for **Boss of the Week**: until someone approves or denies it, an edit updates the review in Staff approvals (people and points; a drop you already chose in the list stays chosen) and adds a **✏️ Post edited** line. If the edit breaks the form, that line says what's wrong and the points stay as they were. After a decision, edits are ignored; when the member edits a post that's already approved (any kind), the bot tells them in the post's thread that the edit changes nothing and to contact Staff (once, not on every edit).

## 2. Automatic denial (no Staff needed)
• **Template not followed**: a field of the form is missing, or a post in the community channel has neither a **Kit/Dust Acquired** nor a **Combat Achievement Acquired** field. The post gets ❌ and the thread gets the right template (both, if the bot can't tell which form it is) with a **📋 Copy template** button. Under it: *If you think the bot made a mistake by denying this, reach out to Staff.* The member posts again as a new message. (Discord doesn't let a bot copy text to someone's clipboard; the button shows the bare template, only to the person who clicks, ready to copy.)
• **Kill-count combat achievements**: the bot looks up the achievement in the OSRS Wiki's list of all combat achievements. If the exact name is a *Kill Count* task, the post gets ❌ and the thread says why, e.g. "Nex Master is a kill-count combat achievement; those don't give points. If you think the bot made a mistake by denying this, reach out to Staff."
• Only an **exact** name is denied automatically (capitals and punctuation don't matter). A close spelling becomes a ⚠️ note for you instead.
• If a member says an automatic denial is wrong, check it on the Wiki. If they're right, tell the bot owner; the member can't resubmit the same CA because the bot would deny it again.

## 3. Check lines on the review
The review only lists what needs a look; a check that passed isn't shown.

**Loot**
• ⚠️ **GE price**: the sold price is outside 70 to 130 % of the Grand Exchange price (OSRS Wiki prices): "much lower/higher than the GE price". Untradeable items (pets…) get "no GE price". **Never an automatic denial.**
• **Receiver/Split capped at 200/30**: the points were limited to the cap
• ⚠️ **Split × members is more than the sold price**: the numbers don't add up

**Combat achievements**
• ⚠️ **tier differs**: the Wiki lists another tier than the form; points use the form's tier, so use **Approve with other points** if needed
• ⚠️ **not in the Wiki's list**: check the name; it may be a kill-count task

**Learners**
• **Only kc up to the cap counts**: the end kc is past the cap
• ⚠️ **Hiscores**: the learner's current kc is below the end kc. That can be the hiscores lagging or a low-level account not on the hiscores.
• **Learner is not a registered member**: fine, learners don't have to be clan members

**All kinds**
• **Not registered, no points** / **Not active, no points**: people named in the form who don't get points
• ⚠️ **Possible duplicate**: the same member had the same submission approved in the last 30 days
• ⚠️ **No screenshot found**: see below

**Boss of the Week**
• ❓ **No drop on this week's list matches**: choose the drop in the list, or deny

## Screenshots
A missing screenshot never stops a submission. Members sometimes post the screenshot as a separate message: the bot waits a minute and uses an image the same member posted in the same channel within 10 minutes (shown on the review like any other screenshot). Without one, you get a ⚠️ line.

## When outside services are down
If the Wiki or the hiscores can't be reached, the submission still comes to you, with a note that the check was skipped.
