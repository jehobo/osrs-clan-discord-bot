# Name changes and nicknames

The sheet always holds a member's **current** in-game name (in lower case) and their old names as **aliases**. A member's Discord nickname is their in-game name.

## How a name change reaches the bot
• **Wise Old Man**: the bot checks the clan's WOM group for name changes every hour.
• **The member**: `{COMMAND} name-change <new name>`. The bot checks the new name on the hiscores first.
• **Staff**: `{STAFF_COMMAND} member rename <member> <new name>` for anyone (with a name pop-up).
• **Application**: if someone applies again with another in-game name, the change is applied at the application.

## What the bot does
1. The new name goes into the sheet; the old name becomes an alias.
2. If the member goes back to an old name, that alias is removed and the name they had becomes an alias (the aliases are swapped).
• **Alt accounts**: when an alt changes its name on Wise Old Man, the bot only updates it in the member's alts column. No notice, no nickname change, not added to the aliases. Alts in the WOM group are checked every hour; alts outside the group get their own name history checked at the weekly check on Monday. More than one rename in a row (A → B → C) ends at the latest name.
3. The Discord nickname is set to the new name.
4. Staff get a notice in **Staff notifications** saying who changed, from which source.

A new name that already belongs to another member in the sheet isn't applied: the member is told to ask Staff, or (from Wise Old Man) Staff get a notice to sort it out.

## Nicknames
• Every application, name change and the weekly check sets the nickname to the in-game name. A nickname that doesn't match is changed back by the weekly check.
• Capitals come from Wise Old Man, because the sheet stores names in lower case.
• The bot can't change the nickname of the server owner or of anyone with a role above the bot's role.

## Names everywhere are case-insensitive
"Zezima", "zezima" and "ZEZIMA" are the same name in every command and form. Spaces, `_` and `-` count as the same.
