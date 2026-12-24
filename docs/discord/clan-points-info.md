# 🏆 {CLAN_NAME} clan points

Clan points show what you do for and with the clan. They decide which **rank** you can reach. There are two kinds:
• **PvM points**: from loot you split with clan members
• **Community points**: from kits and dusts, combat achievements, teaching learners and clan events

Check your points any time with `{COMMAND} points check` (or add a name to look up someone else).

## 💰 PvM points: split loot
• **1 point per 1m GP**, rounded to the nearest million (2.4m → 2, 2.5m → 3)
• **The one who got the drop**: the item's sold price, **max 200 points** per item
• **Everyone who got a split**: their split, **max 30 points**
• The loot must be split between **2 or more clan members**. Solo drops, FFA and splits with people outside the clan don't count.
• **One item per submission**
Example: an item sold for 84.6m, split 21.2m between 4 members → the receiver gets 85, the three others 21 each.

## 🎒 Community points
**Kits and dusts** (CoX, ToB, ToA): **25 points** for every clan member in the raid, including the one who got it.

**Combat achievements**: per clan member present: **Elite 4**, **Master 5**, **Grandmaster 6**.
❗ Kill-count tasks (like "Nex Master") don't give points and are refused automatically.

**Teaching learners**: **5 points per raid** you teach, for every teacher. Raids only count until the learner reaches:
• ToA, CoX: 20 kc
• ToB: 50 kc
• TFA (The Fractured Archive): 25 kc
• CM CoX, HM ToB: 10 kc
Example: teaching a ToB learner from 45 to 55 kc → only 45→50 counts → 5 raids → 25 points per teacher.

**Events**: points for other clan events (Bingo, rallies…) are given by Staff per event.

## 📅 Skill of the Week and Boss of the Week
Every week, from **Wednesday 11:30 UK** (the game update) to the next Wednesday. The new skill and boss are announced in {WEEKLY_EVENTS_CHANNEL_ID} a day before, on Tuesday; the Boss of the Week password follows at 11:30.
**Skill of the Week**: gain the week's XP target in that skill and you get **40 Community points**. Nothing to submit: Wise Old Man tracks it, the points come after the next update.
**Boss of the Week**: every drop on the week's list is worth BoTW points. The **recipient** gets them all, everyone else in the team **half**. Reach a threshold (listed in each week's announcement) and you get its PvM and Community points after the week. Your screenshot must show the **password** and the date (clan event plugin). After each approved drop, the thread shows your BoTW points so far this week and the next threshold. Check your score any time with `{COMMAND} botw score`. The week's Wise Old Man competition (linked in the announcement) shows everyone's kill count. If the week has a **kill count reward** (e.g. 25 KC), you get its BoTW points once when you reach it, with nothing to submit; they are added after the week. After the week the results (winner and everyone's points) are posted in {GENERAL_CHANNEL_ID}, for Skill of the Week too.

## 📝 How to submit
Post the form below as one message in the right channel, **with a screenshot**. Name clan members with an @mention, `me`, or their in-game name.

**Loot** in {LOOT_CHANNEL_ID}
```
Boss attended:
Loot(s) received:
In game name of who received drop:
Name of members that received split (excluding receiver):
Item sold for:
Split per team member:
Screenshot:
```
**Kits and dusts** in {COMMUNITY_CHANNEL_ID}
```
Boss Attended:
Kit/Dust Acquired:
Who Received Loot:
Name of Members Present:
Screenshot Proof:
```
**Combat achievements** in {COMMUNITY_CHANNEL_ID}
```
Combat Achievement Acquired:
Achievement Tier (Elite, Master, GM):
Name of Members Present:
Screenshot Proof:
```
**Boss of the Week** in {BOTW_CHANNEL_ID}
```
Loot:
Recipient:
In attendance:
Screenshot:
```
**Learners** in {LEARNER_CHANNEL_ID}
```
Boss/raids?:
Who is teaching?:
Name of learner(s)?:
Starting & ending Killcount?:
Screenshot(confirmation from learner):
```

## ✅ What happens next
• The bot checks your post. If a field of the template is missing, your post gets ❌ and the bot sends you the template in a **thread under your post**, with a button to copy it: post your submission again as a new message.
• Small typos, extra spaces or capitals in the field names are fine, as long as every field is there.
• Think the bot denied your post by mistake? Reach out to Staff.
• If a field is empty or the bot can't read it, it tells you in that thread. **Edit your post** to fix it and the bot checks it again.
• Forgot the screenshot? Post it as a separate message in the same channel within 10 minutes.
• Staff then approve or deny it. Your post gets {ACCEPTED_EMOJI} or ❌, and the thread shows who handled it and how many points everyone got, or why it wasn't approved.
• Once Staff have it, edits don't count anymore, except for **Boss of the Week**: until Staff approve or deny it, an edit (e.g. someone added under In attendance) updates what Staff see. After that, ask Staff: if you edit a post that's already approved, the bot reminds you in its thread.

## 🎖️ Ranks
You need **both** the PvM and the Community points for a rank:
• **Recruit**: entry requirements
• **Corporal**: 100 PvM · 50 Community
• **Sergeant**: 200 PvM · 150 Community
• **Lieutenant**: 350 PvM · 300 Community
• **Captain**: 750 PvM · 500 Community
• **General**: 1,500 PvM · 700 Community
• **Colonel**: 3,000 PvM · 1,000 Community
• **Commander**: 4,500 PvM · 1,750 Community
• **Admiral**: 6,000 PvM · 2,500 Community
From **Lieutenant** up, ranks also have extra requirements (Combat Achievements, total level, kill counts, items), and each rank needs those of the ranks below it too.
• **Corporal** and **Sergeant** come automatically as soon as your points reach them, and so does **Captain** once you're a Lieutenant with enough points and a 2,000 total level on the hiscores.
• For **Lieutenant and higher**, post `Rank requested: <rank>` with screenshots (Combat Achievement tier, items) in {RANKUP_CHANNEL_ID}. You can ask for the highest rank you qualify for directly.
• `{COMMAND} rank` shows which ranks your points reach and what you still need for each.
• You're congratulated as soon as Staff have given you the rank in game, and at the start of every month in general chat (together with everyone who **maxed** that month).

## ❓ Good to know
• Changed your in-game name? Use `{COMMAND} name-change` so your points stay linked to you.
• Only active and trial members get points.
• Questions about your points? Ask Staff.
