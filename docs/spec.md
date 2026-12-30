# FaB Sideboard Companion – Spec

Oct 27, 2026 · @Travis

## Overview \& scope

A companion tool you run after building a deck on Fabrary: it stores sideboard plans as rules, re-resolves them whenever
the decklist changes, and prints tournament-ready matchup notes. The goal is that a small deck edit or a meta shift
takes minutes to absorb, not an evening of fixing broken plans.

**In scope**

* Classic Constructed first, then Silver Age (SAGE) and Living Legend (LL); other constructed formats later. Draft and
  sealed are out.
* Per-matchup card swaps, turn-order choice (go first, go second or no preference), and free-form notes.
* Import from Fabrary's exports: the card list txt, the decklist registration pdf, or both. Either one carries the decklist; the PDF also
  carries the existing Fabrary matchups, which import by themselves.
* A single user for now; sharing is a possible later step.

**Out of scope**

* Deckbuilding. The decklist is owned by Fabrary; this tool only reads it and syncs changes.
* Editing matchups back in Fabrary (see Fabrary integration).

## Format \& deckbuilding rules

Each deck belongs to exactly one format, and validation follows that format's rules.

**What counts toward a decklist**

| Part                             | Counts toward decklist | Sideboardable     | Notes                                           |
|----------------------------------|------------------------|-------------------|-------------------------------------------------|
| Hero                             | No                     | No                | Required; every deck has exactly one            |
| Deck cards                       | Yes                    | Yes               | Make up the match deck                          |
| Mechanologist action equipment   | Yes                    | Yes               | Deck cards: they go in the match deck           |
| Cards that flip into a Demi-Hero | Yes                    | Yes               | Deck cards                                      |
| Demi-Hero cards                  | Yes                    | No                | Not in the match deck; always available         |
| Equipment and weapons            | Yes                    | Yes, as a loadout | Equipped into zones, not shuffled into the deck |
| Tokens                           | No                     | No                | Ignored                                         |

**Equipment zones:** head, chest, arms, legs, and two hand slots. A two-handed weapon fills both hand slots; one-handed
weapons and off-hand equipment fill one each.

| Format                   | Decklist (card pool) | Match deck                                    | Copies per card |
|--------------------------|----------------------|-----------------------------------------------|-----------------|
| Classic Constructed (CC) | Up to 80             | 60 or more; over 60 only in fat-deck matchups | Up to 3         |
| Silver Age (SAGE)        | Up to 55             | Exactly 40                                    | Up to 2         |
| Living Legend (LL)       | Up to 80             | 60 or more; over 60 only in fat-deck matchups | Up to 3         |

Legendary cards are limited to 1 copy in every format.

**Living Legend** is played by every adult hero, Living Legends included; young heroes are not legal. It has its own
banned and restricted lists. A decklist, and each match deck, holds at most 1 copy of a restricted card, counted over
all colors of the name (a restriction that names one color counts only that color).

**Decklists below the maximum** are legal but get a warning, since there's currently no reason to bring fewer cards than
allowed.

**A card is identified by name and pitch.** Copy limits count each name-and-color separately, so rules, tags and counts
all refer to cards by name plus pitch. Pitch values are 1 (red), 2 (yellow) and 3 (blue), plus one purple card that
pitches for 4. Cards without pitch, like most equipment and weapons and some deck cards, get pitch 0 ("white") and are
shown by name alone. White is an ordinary pitch value everywhere: "same pitch" in fixes, and its own group
in the pitch curve. White and purple are never flagged for pitch counts.

**What the counts include.** Decklist totals include deck cards, equipment, weapons and Demi-Heroes. Match-deck counts
include deck cards only: Mechanologist action equipment and cards that flip into a Demi-Hero count; equipment and
weapons in zones, Demi-Hero cards, the hero and tokens don't.

**Terms used in this spec.** The *main deck* and *default loadout* are what you'd play with no sideboarding. The
*sideboard* is the remaining deck cards, equipment and weapons in the decklist; Demi-Hero cards are never part of it. A
matchup's configuration is chosen from the main deck plus the sideboard.

**Where the default loadout comes from.** Equipment and weapons in the main deck form the default loadout; those in the
sideboard are sideboard equipment, and so are main-deck equipment and weapons that aren't in the default loadout, such
as spare copies.

**Editing the loadout.** The Deck tab is the only equipment control and is always editable. One row each for Hands,
Head, Chest, Arms and Legs lists every equipment card and weapon of the deck that can go there, alphabetically, with
its icon (Hands: one entry per copy; the zone rows: one per card); worn items are highlighted. One click wears an item,
another click takes it off. In a zone row a click swaps whatever the slot holds. The hands take a two-handed weapon, or
up to two one-handed items, plus a quiver beside a bow; wearing an item removes only as much as needed, the rightmost
worn item first. An item the hero can't use is greyed out and says why. Wearing a sideboard item moves one copy to the
main deck; an item that stays in main but is taken off remains there as a spare. If the main deck holds more than the
slots allow, the contested groups start empty and each must be worn or left empty (for the hands: no weapon or
off-hand), as long as something stays equipped; a warning names them until then. An open pick never holds up an import
or a sync (see Deck import & sync). An import or sync with no pick of yours (none now, none stored that settles it)
picks by itself (owner decision): per slot group the item most of the PDF's matchups use (a main copy no matchup cuts,
plus what a matchup brings in), then the first by name and pitch, keeping only what fits beside the rest; the deck says
what it picked, with a warning to check it on the Deck tab. Deck edits and card data updates still ask. The worn set
is stored as the deck's default-loadout choice when it differs from what the main equipment gives by itself.

Clicking another item over a Modular copy you put in a slot takes that copy off; an automatically placed copy moves
to a free slot instead, and comes off only when none is free.

**Zone-less Modular equipment** is offered in all four zone rows, once per card, with the number of unassigned copies
when the deck holds several; once every copy is assigned the card is only shown in the rows holding one. The chosen
slots are stored with the deck when they differ from the automatic placement (free slots in head, chest, arms, legs
order, copies in name order). They only decide where copies go: when a matchup leaves too few free slots, the copy
dropped is still the last in name order, and a stored slot that is taken is ignored. The deck page and matchup pages
show the slots; the PDF prints none.

**Main-deck size is free.** Players build mains under 60 (add when siding), at exactly 60 (swap) or over 60 (trim when
siding), so the main deck itself is never size-checked; only resolved matchup decks are.

## Core concepts \& data model

The central idea: plans store intent (rules), and the concrete in/out list for a game is computed fresh from the current
decklist every time. Nothing stored points at a specific deck version, so nothing breaks silently.

| Entity                 | What it holds                                                                                                                                                                                                                                                                             | Scope and notes                                                                                                                                                                                                                                                                                                                                                |
|------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Deck                   | Its own id (its identity), name, one format, your hero, optional Fabrary link, Fabrary name (separate from your own name), last-modified time (any saved change; moving to new card data is not one), turn-order default, default-loadout choice (when the main deck holds more equipment than the slots allow), PDF split mode (which split a sync from a PDF preselects: Fabrary's, inferred, or your saved one; a new deck keeps yours), current card-database version, match-deck statistic tags in your order | The Fabrary link is metadata: stored whenever a card list txt carries it, never asked for, not unique (several decks may share one, e.g. versions of one Fabrary deck). The hero never changes on a sync. Deleting a deck (always confirmed) removes everything stored for it; its id is never given to another deck |
| Deck version           | The decklist by zone (main-deck cards, default loadout, sideboard cards, sideboard equipment and weapons, Demi-Heroes) with counts                                                                                                                                                        | One per approved sync                                                                                                                                                                                                                                                                                                                                          |
| Card                   | Identified by name and pitch, or by name alone for cards without pitch; cost, power, defense, types, keywords, class/talent, Legendary, equipment zone or hand use, legality per format                                                                                                   | From the pinned card database, never edited by hand                                                                                                                                                                                                                                                                                                            |
| Card tag               | Inferred tags, your role tags, including the `core` lock, and your combined tags (stored as their formula). Every tag keeps a ranked list of its cards                                                                                                                                    | Per deck. New cards join the bottom of a ranking (several at once in alphabetical order)                                                                                                                                                                                                                                                                       |
| Opponent hero          | Hero and legality per format (from the card database), plus your tags (e.g. "arcane-heavy", "Go first")                                                                                                                                                                                   | Tags are per deck: which traits matter depends on the deck you're playing, and they change over time                                                                                                                                                                                                                                                           |
| Rule                   | Optional short name, condition, lines, scope (general or one hero), priority within its scope, per-matchup on/off                                                                                                                                                                       | Per deck. Lists and flags show the name when set, else a summary of the lines. A hero's rules are shared by its plans, each switching them on or off                                                                                                                                                                                                         |
| Matchup                | One plan against one opponent (a hero, or a class, talent or opponent tag) for one deck: plan kind (plain, going first, going second or a named variant), its rules, turn order, notes, fat-deck marker, acknowledged warnings (stacking ones per deck), status                                                                   | Exists only once created (see Matchup lifecycle). A hero can have several (see Several plans per hero)                                                                                                                                                                                                                                                         |
| Resolved configuration | The computed match deck and loadout for one matchup, plus flags                                                                                                                                                                                                                           | Regenerated on demand, never the source of truth                                                                                                                                                                                                                                                                                                               |

## Matchup lifecycle

A matchup exists only once it is created: by the Fabrary import or by hand. Legal
released heroes without a matchup appear in a **Not started** list in the UI. Unreleased heroes without a matchup
(release date in the future or unknown) are in a separate, collapsed **Unreleased** list with their release dates, from
which matchups can be created too; a hero moves to Not started on its release date. The app setting "Show unreleased
heroes" (Settings, app-wide, default on) hides that list and does not affect existing matchups. Heroes in
either list never print on the PDF. Heroes a class or tag matchup covers are in neither (see Class and tag
matchups).

A Living Legend deck's Matchups list also offers **Create N matchups**: one empty matchup per Living Legend hero (the
`living_legend` mark of the legality data) that has no matchup, archived ones included, and that no class or tag matchup
covers. It never changes or deletes a matchup, and is shown only while a hero is missing.

The list shows what is wrong. A row that needs attention names its first open flag in short form, with "+N" for more;
a tooltip has the full messages. **Needs attention (N)** shows only the matchups with an open flag or no hero yet (the
other sections are hidden), combines with the search, and is offered only when there are some. With it on, a matchup
that becomes Ready stays until another one is opened. The search also finds heroes by class and talent in every
section, and a search or filter without a match says "No matches".

| Status          | Meaning                                                                                                   | On the PDF                                                                              |
|-----------------|-----------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| Ready           | No errors, no unacknowledged warnings                                                                     | Printed                                                                                 |
| Needs attention | Errors (a card or the hero gone from the card data is one) or unacknowledged warnings                     | Printed with a NEEDS ATTENTION marker (an option, on by default)                        |
| Archived        | Archived by you (suggested when the hero is not legal in the deck's format)                               | Never printed. Restored automatically when the hero becomes legal again               |

* **Archiving is a suggestion (owner decision).** A matchup whose hero is not legal or is banned in the deck's format
  is Needs attention with that error and still prints; the app suggests archiving it, however it became illegal (card
  data update, import, deck format change). Archived matchups are in an Archived (n) list (Open; delete from the
  matchup page); their rules stay and a sync review leaves them alone. A card data update restores archived matchups
  whose hero is legal again (#33); the update summary lists
  them. The app setting "Archive illegal heroes automatically" (off by default) makes a card data update archive them
  itself, with the same summary.
* **Matchups without a hero.** The Fabrary import creates a matchup it can't map to one plan under its Fabrary name,
  with no hero (see Deck import & sync). No general rule applies to it; it holds only its own rules and prints under
  that name, with no marker. It never covers a hero, gets no suggestions and is never archived. Picking its hero (one
  or several), class or tag later keeps its notes, turn order, swaps and acknowledgments; with several heroes the
  others get copies. Rules the picked hero already has stay off in it, and its own stay off in the hero's other plans.
* A deck card missing from the card data (or no longer fitting its zone) is left out of the decklist and is an Error on
  the deck and on every matchup of the deck; it returns by itself if the card data has it again. A matchup whose
  opponent hero is missing from the card data has that Error, is Needs attention and still prints: its own rules and
  the rules of its tags apply, as for a hero with no card.
* An unset turn order never causes Needs attention, because the deck default fills it.
* A pending sync is shown on the deck, not as a matchup status: matchups keep resolving against the last approved deck
  version until the sync review is done.
* Deleting a matchup is always an explicit action; the tool never deletes one on its own.
* The matchup list, Not started, Unreleased and the matchup page name heroes as under "Hero names" and sort by that
  label (Unreleased by release date first). The page shows the full name under its title when the label differs.
  Filtering the heroes also finds them by full name.

### Several plans per hero

A hero can have several plans, each a matchup of its own with its own rules switched on, notes, status and
acknowledgments: the plain matchup, **Going first**, **Going second**, and custom variants you name (at most 40
characters, unique per hero ignoring case, not the name of another kind; renamable). No plain matchup is required.
A going first or going second plan says what to do when you end up there; it has no turn-order choice of its own.

* A new plan is added from the matchup page, or from Not started and Unreleased. It starts from the hero's rules you
  tick (all are ticked at first); a rule is shared, never copied.
* A new hero rule made on a plan's page is on in that plan only; switch it on from another plan's page to share it.
  Editing or deleting a shared rule affects every plan that has it on, and the page says which.
* Deleting a plan also deletes the hero rules that are on in none of the remaining plans; deleting the last one
  deletes all of the hero's rules. The dialog counts them first.
* A hero with any plan is not in Not started. Archiving and restoring apply to all of a hero's plans.
* Lists show one row per plan, named "Hero", "Hero — Going first", "Hero — Going second" or "Hero — name", in that
  order. Sync review, new sideboard cards and suggestion previews work per plan.
* A matchup page shows the plan badges only when the hero has more than one plan, or its only plan is not the plain
  one; "+ Plan" is always there.

### Class and tag matchups

A matchup can target one class, one talent or one of the deck's opponent tags instead of a hero (#134), for an
opponent you only know that much about. "Go first" and "Go second" can't be targets.

* It is a plan of its own with its own match deck, notes and status; a covered hero's matchup is not affected. A class
  or talent covers the heroes that have it or its Essence (Essence is no target of its own); a tag covers the heroes
  tagged with it.
* Rules: the general rules whose condition names the target, then the target's own rules. No other general rule applies.
* Plans work as for heroes (plain, going first, going second, custom). Turn order is the matchup's own choice, else the
  deck default.
* It is created on the Matchups tab ("New class/tag matchup…", only the plain plan, one per target) or by the Fabrary
  import. It is never archived and never deleted automatically.
* Covered heroes without a matchup leave Not started and Unreleased for a collapsed
  **Covered** list (shown when not empty, unreleased heroes included) that names the covering targets and can still
  create the hero's own matchup.
* Lists and the PDF sort targets by name among the heroes and mark them "class", "talent" or "tag".
* A tag a matchup targets stays an opponent tag without any hero; renaming it renames the matchup and its rules.
* Rule suggestions ignore the swaps of target matchups, but a suggested general rule that would change one shows it in
  the preview. The "matches N heroes" lines also count the class and tag matchups a condition names.

### Hero names

An opponent hero is labeled by its selected alias, else its short name, else its full name; stored data keeps hero identity
by full card name. The short name is the moniker (the part before the comma), or the first word of a comma-less name
(Dorinthea, Dash, Kassai, Gravy); Data Doll MKII and Dr. Mortimer keep the whole name, and Professor Teklovossen is
Teklovossen. It is ambiguous, so the full name shows, when another released hero legal in the deck's format shares it
(unreleased heroes don't count against released ones, with no exception: an unreleased "Kassai" and a released
"Kassai, ..." may both read "Kassai" until the release date; for an unreleased hero all others count) or when it is
another hero's selected alias. A hero not legal in the format, banned or gone from the card data is never shortened.

Aliases are app-wide: a hero can have any number of them, added and removed on the "Hero aliases" page (opened from
the top bar's Settings panel, with or without an open deck; every change saves at once). At most one alias per hero is
selected (selecting another deselects the first; the selected one can be unselected): it is the hero's display name and
replaces the short or full name wherever the hero is labeled, the PDF included. An alias is refused when it equals
(case-insensitive, loosely compared like card names) another hero's alias, full name or short name, or "mirror"; no
two heroes share an alias (owner decision). Prefilled, each selected: "Arakni, Marionette" = Mario,
"Arakni, Huntsman" = Huntsman, "Arakni, 5L!p3d 7hRu 7h3 cR4X" = Slippy. The spelling "Arakni, 5L!p3d 7hRu 73h cR4X"
is a card-data mistake for the same card: both count as one hero.

The Fabrary matchup import matches a matchup name against every alias of a hero, selected or not, besides its full and
short names. "Mirror" is a built-in alias of the open deck's own hero, in that import only: it is never stored, listed,
selected, removed or shown (not a label, not in the PDF), and it follows the deck's hero.

### Hero art

A hero's face is shown as a round portrait on each matchup (list, grid, editor), and the deck's hero
art fills the left of the deck banner (fading into the page background on its right edge, in the theme's colors) and the banner's text starts inside that edge, overlapping 10 to 20% of the art. The art is Legend Story Studios'
and its artists' and is credited in the About dialog; the card data update downloads it to the user's machine. A hero
without art (not downloaded, or the update failed for it) shows its initials as before. The printed PDF has no art.
`docs/card_data.md` ("Hero art") says how it is fetched and cropped.

A deck's pages draw this banner lower (104 px, owner decision) and hold the tabs, "Update from Fabrary" and "Download
PDF" in it, beside the name; a long deck name is cut short, and a window under 1024 px puts the tabs below the name.

The deck list shows each deck as the same component at its full height (165 px, owner decision): rounded
borders, the hero art, name, subtitle and the color bar (the main deck's cards by pitch 0 to 4,
then the loadout equipment and weapons; empty sections hidden),
with the deck's buttons in a strip below. The decks page's own top banner shows one dedicated image per color scheme
(owner-provided) instead of hero art: it starts at the left edge at the banner's height, in a narrower window its
middle shows, and its edges (sides, top and bottom, also where the image ends or is cut) fade into the page. The text
is never faded. The app has a light and a dark color scheme: it follows the system by default (owner decision), a
switch in Settings overrides it (remembered in the browser), and the other banners look the same in both.

## Deck import \& sync

Decks come in through Fabrary's exports, not its API (see Fabrary integration). The **card list txt** carries the deck
name, format, hero, decklist and, in its footer, the deck link; the **decklist registration pdf** carries the hero, the decklist and
every matchup's changes, turn order and notes, but no deck name, format or link. Neither says which cards are in the
main deck and which are in the sideboard.

**Deck identity.** Each deck has its own id in the tool; you open a saved deck to continue from its last known sideboard
state. The Fabrary link is optional metadata: it is stored whenever a card list txt carries it and is never asked for. A
deck can be deleted from its page after a confirmation; its versions and everything else stored for it go with it, and
its id is never reused.

The Decks page holds the one **drop box** (the whole page on a first visit): it takes a card list txt (a file or pasted
text), a decklist registration pdf, or both, and tells them apart by content. Dropping, choosing or pasting only fills
it; the box holds at most one of each (a second replaces the first), at most 2 MB each, and "Import" reads them. Import
always creates a new deck, whatever saved deck has the same link or hero. The format is asked only when the exports and
the matchup heroes leave it open. The deck then opens on Matchups with a dismissible banner (matchups imported, matchups
without a hero, cards no matchup mentions, import notes).

A later export goes through the deck's "Update from Fabrary" (in the banner). It opens a dialog on the open
deck, never leaving it: it takes the same box (PDF and/or card list txt), refuses an export for another hero, then shows
the one-page sync review (deck changes, the split choice when it matters, decklist changes, things to check, the import
log) with Confirm and Cancel. A sync that changes no matchup and suggests no core change is saved at once with a "Deck updated" banner;
otherwise it
is stored as a pending review and the deck opens on its Review page (Change handling). A stored sync that only waits for
a default loadout pick can only be discarded there: the web app doesn't offer that pick (owner decision).

* **Decklist registration pdf only:** a new deck whose hero is legal in exactly one format, ignoring bans, takes that
  format (a SAGE-banned hero still means SAGE; a Living Legend means LL). A hero legal in CC and LL (every adult
  CC hero is) takes CC when the matchups name at most 3 distinct heroes that are LL only, else LL (owner decision: CC is
  by far the most popular format, and at most 3 heroes rotate in a single weekend; the matchup names are read as in
  the matchup import, aliases included; the deck's settings change it later); without matchups, or a CC-banned hero,
  you pick. A hero legal in other combinations leaves you to pick one of those; a hero legal in none, any format (the deck then shows
  the legality errors). A sync into an existing deck keeps that deck's format. The PDF's file name is Fabrary's deck
  name ("<name> deck list.pdf"; the suffix is dropped in any case or spacing, with a browser's " (1)" after it): it
  becomes the Fabrary name, and a new deck's own name. Without a usable file name a new deck is named after its
  hero. The PDF's "Pitch 0 / Pitch 1 (Red)" column doesn't tell pitchless from red cards, and long names may be cut
  short with "..."; both are resolved with card data (the pitchless-or-red version that is not a token, or the token
  when every version is one, which is then dropped like any token; a cut name matches the exact name first, then the
  one card whose name starts with it).
* **Card list txt and decklist registration pdf together:** their decklists must agree. If they differ, the import stops and asks for new exports.
* **Unknown cards:** a card missing from the pinned card database (for example from a set the pinned data doesn't have
  yet) fails the import with a clear message naming it. A card of a saved deck that leaves the card data later does
  not block the deck: it shows as an Error (see Matchup lifecycle), and the next sync or edit drops it, listing it first.
* **Matchup lines that can't be read** never fail the import: a line naming an unknown card, a card the decklist
  doesn't hold, a card that can't be sideboarded, or a name image or cut name that matches no card or several, is left
  out; one adding or cutting more copies than fit keeps what fits. Each such line is a warning on its matchup, and the
  rest of the matchup imports. Such a matchup is not used to cross-check the split.

1. **First import of a deck.** Give the card list txt, the decklist registration pdf, or both. The deck is created at
   once, without a review, and opens on its Matchups tab with the dismissible import banner (the split line, split
   notes, import warnings, the import log). With a PDF, the tool infers main vs sideboard
   from its matchups (a card a matchup adds was in the sideboard; one that is only cut was in main; an untouched equipment card
   rivaling a cut one for a head, chest, arms or legs slot is sideboard; the matchup sizes
   cross-check the result). Without a PDF everything starts in main. A new deck's PDF split mode is *keep*. Its PDF's
   matchups import at once (see Matchup import from Fabrary below). A new deck whose default loadout
   needs a pick is saved without it; you pick on the Deck tab, and the matchups wait for that and import when the pick
   is saved.
2. **Later syncs.** Open the deck, choose "Update from Fabrary" and give the card list txt, the decklist registration pdf, or
   both (see Import target). It has a
   one-page review: deck fact changes, the split choice when needed, decklist changes, things to check, the import
   log, Confirm and Cancel; no loadout and no card editor. After a card list txt, the last approved main/sideboard
   split carries over; new cards and changed counts are placed (added copies go to main; removed copies come out of
   the sideboard first, then main). After a decklist registration pdf the review asks **only when your saved split and
   Fabrary's split (inferred from the matchups) give different decklists**: it lists just the cards placed differently
   and each option's changes, with your last pick (the deck's **PDF split mode**) preselected; Confirm saves the pick.
   It also asks when the preselected split changes nothing but the other would. A PDF with no matchup pages keeps your
   saved split, and the review says so. Nothing is saved until you confirm (see Change handling); the approved
   decklist then becomes a new deck version. A sync that leaves a default-loadout slot open is not held up: it is
   stored as "Review pending" and can only be discarded in the web app (see above). The PDF's matchups import after the sync when the PDF
   split mode it saves is *Infer* (the review's pick, else the stored one): only missing ones are added, existing
   matchups are never changed or deleted. While the sync is a pending review they
   wait and import when you apply it; a discarded review imports nothing. A sync in *Keep* mode imports no matchups.
3. **Editing a saved deck.** The Deck tab's default loadout and "Main and sideboard" are always editable. "Save" and
   "Cancel" stay at the bottom of the view, below the split editor, and work after the first change; undoing it
   drops it. Leaving the tab or "Update from Fabrary" with unsaved changes asks Save, Discard or Stay, and closing
   or reloading the page shows the browser's own question. A matchup's note is saved a moment after typing stops and
   on leaving the field, and shows that it is saving, saved or why it failed. Nothing an edit brings up moves the
   cards, here or in the matchup editor: messages, flags and suggestions are shown in the column beside them. Save
   works like a sync (a new version; matchups that change are reviewed first; a Save that only moves a Modular card
   to another slot needs no review, though it can reopen an acknowledged empty-slot warning); moving a card sets the
   PDF split mode to *keep*. Cards that left the card data are listed and dropped by Save. Editing is disabled while
   a review is pending. A pending review is stored per deck and survives restarts; a card-database update re-stages
   it against the new card data.

**Cards no matchup mentions.** The PDF doesn't mark the sideboard, so a sideboard card no matchup brings in is inferred
as main. After an import with an inferred split, the tool reports how many deck cards main holds beyond the default size
all matchups agree on (no number when the sizes disagree or a matchup lost a line) and the main deck cards no matchup
adds or cuts (loadout equipment and weapons are left out: the matchups don't tell). Nothing moves by itself and nothing
blocks the import or the PDF. You choose copies to move to the sideboard; the move is saved like a split editor Save (a
matchup that changes is reviewed first, the PDF split mode becomes *keep*), and the report then shows what is left.

**Matchup import from Fabrary (decklist registration pdf)**

* Each Fabrary matchup's added and removed cards become the lines of one hero rule; equipment and weapon lines change the
  matchup's equipment pool (main equipment plus or minus those lines), not what is worn: the matchup wears that pool's
  loadout, derived like the default loadout, and only differences from the default loadout become lines, and only as
  swaps (an item that has no partner to swap with is left out, with a warning on the matchup). Where
  the pool holds several items for one slot, the item the matchup added is worn first; otherwise the default loadout's
  choice if it is still in the pool. If that still leaves several, nothing is asked: an item the matchup adds comes
  before one it keeps, then the first by name, then pitch, with a warning on the matchup (owner decision). A zone is
  left empty only when no pool item fits it; a rule never empties or fills a slot.
* **Every matchup imports at once (owner decision).** A matchup whose name maps to a plan is created for it. Every
  other one (an unclear name, several heroes, a later name reaching a plan an earlier name of the PDF took) is created
  **without a hero**, under its Fabrary name: no general rule applies to it, even when the name reads like a class or
  tag; it holds only its own rule, so it prints what Fabrary had. The same name twice gets " (2)" on the second; a blank
  name is "Unnamed matchup". A hero, class or tag is picked for it later (see Matchup lifecycle). The result says what
  was imported and skipped.
* Fabrary matchup names are free text: a hero, a class, an archetype ("Aggro", "Fatigue") or a custom name. A name that
  starts with the full name, an alias or the short name (moniker, or first word: "Zyggy") of exactly one hero legal in the
  format, or with a class or talent, maps to a plan, the rest picking it: nothing (or "matchup") the plain matchup, a
  turn-order word ("first", "2nd", "going 1st", "go second", ...) Going first or second, any other words a custom
  variant named by them ("Mario: Anthony" is the variant "Anthony" against Arakni, Marionette). Anything else (tags and
  archetypes, a short name several legal heroes share, a list of heroes, a rest that can't be a variant name as
  written) has no hero yet.
* Notes go into the matchup's notes with their line breaks; Fabrary's own wraps are joined back into flowing text
  (a break is kept at a blank line, when the next word would have fit, or before a list item or indented line).
* Turn order comes from Fabrary: "Go first" and "Go second" set the matchup's turn order; "No preference" leaves it
  unset, so the opponent's turn-order tag or the deck default applies. Going first and going second plans don't take
  it.
* A matchup bigger than 60 cards is imported as a fat-deck matchup.
* A later decklist registration pdf must be for the deck's hero, or the import stops. A matchup that no longer fits
  the deck (a card no longer in the decklist, more copies cut than main has, more added than the sideboard has) is
  imported as far as possible: those lines are left out or reduced, and the matchup carries a Warning for each, to
  review and acknowledge.
* Each imported matchup remembers the Fabrary name it came from, also after its hero is picked. A later import skips
  every Fabrary matchup whose name a stored matchup came from, and
  every name that maps to a plan the deck already has; it never overwrites or duplicates a matchup.
  A matchup you deleted after its import returns with the next sync whose PDF has its name.
* **Core lock at import (owner decision).** When a deck had no stored matchup (an archived one counts) and the
  import creates some, every main-deck card that no non-archived matchup boards in or out (by its resolved result,
  tag rules included) is tagged `core`; the owner can remove the tag. Loadout equipment is never tagged. Later PDF
  matchups of a deck that has matchups tag nothing; the sync review suggests (Change handling). A failed tagging
  leaves the import done.
* Rule suggestions run after the import, so repeated patterns can become general rules. When there are any, the deck
  page says so and offers to review them; imported plans stay as hero rules until you apply one.

**Import target.** The open deck decides where an update goes; the Decks page's Import always makes a new deck.

* "Update from Fabrary" takes an export for the open deck's hero only: a sync never changes a deck's hero (on Fabrary a
  new hero means a new deck), so another hero is refused.
* A deck updated from an export that carries a link takes that link (see Link rule).
* There is no target choice and no choice between decks that share a link: the deck you open is the one that changes.

**Link rule.** A deck updated or created from an export that carries a link takes that link, replacing its own. Other
decks keep theirs: several decks may share a link. A sync updates the deck's Fabrary name from a card list txt (else
from the PDF's file name) and never changes its own name. A new deck's own name starts as the PDF's file name, else
the card list txt's name, else the hero's.

A new deck starts empty.

**Deck page (owner decisions).** The deck page shows three display counts under the Fabrary link, each with its
breakdown as a caption: **Decklist** (the total, no "of at most N"); **Main Cards** = main-deck cards plus main-deck
equipment and weapons, including spare copies the slots can't hold ("60 deck cards + 6 equipment"); **Sideboard
Cards** = sideboard deck cards plus sideboard equipment and weapons plus Demi-Heroes, which always count on the
sideboard side ("6 deck cards + 7 equipment cards + 1 Demi-Hero", the Demi-Hero part only when there are any). Main
+ Sideboard = Decklist. They are shown once and follow the unsaved edit of the card split and equipment. These are
display counts only: the format checks (match deck sizes) are unchanged. Deck checks are information only until
matchups (acknowledging is M2); the section, and each of its Errors / Warnings / Info groups, is hidden when it has
nothing to say. The default loadout sits under the header and Deck settings, lists the hands first ("(2H)" for a
two-handed weapon), and each equipment card and weapon, there and in the decklist, gets a small one-color icon
(game-icons.net, credited in About) taken from its card data: one per equipment type (head, chest, arms, legs,
off-hand, quiver, perched companion, zone-less Modular, empty hands, unknown) and one per weapon subtype.

**Pitch count flag (app setting).** A global switch (default on), and for red, yellow and blue each a switch and a
threshold in cards (at least 1). By default only blue is on and every threshold is 1. White (pitchless) and purple have
no setting and are never flagged. The settings are app-wide, saved in the deck library file, and apply to every
deck and matchup at once. They are changed in the top bar's Settings panel (without the PDF's pitch and needs-attention marker, which are
print settings) and save at once.

**Other import sources.** The official fabtcg.com decklists come in v2.

## Tags

Tags are what rules match against, so they decide how smart propagation can be. Some come free from card data; the
strategic ones are yours.

| Kind      | Applies to      | Set by                       | Examples                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
|-----------|-----------------|------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Inferred  | Your cards      | Card database, automatically | Pitch (`pitch:0` for white), cost, power, card type, defense value, keywords like arcane barrier or go again, class/talent. Cost and power tags only when the card has a number. `defense:none` covers no defense, variable (`*`) defense and defense 0 (owner decision), never also `defense:0`. Type tags only for card types (action, attack, instant, aura, item, equipment, weapon, resource, block, mentor, ally, Demi-Hero, landmark, companion, ...) and equipment slots (head, chest, arms, legs, off-hand, quiver), plus a hero moniker the type line names (`type:scurv`, `type:arakni`, `type:puffin` for Polly Cranka); weapon kinds, hands, generic and other subtypes give none. A numbered keyword gets both forms (`kw:ward` and `kw:ward-x`, `kw:arcane-barrier` and `kw:arcane-barrier-1`). How the card has it adds `kw-unconditional:` (printed on its own) and/or `kw-conditional:` (under a condition, trigger or ability, or given to something else), bare form only; a keyword the text only mentions ("If it has **stealth**") gives no `kw` tag at all (owner decision). Specialization, Essence (and its split leftovers on Essence cards) and Legendary entries and card-type words in the keyword list give no keyword tag. Token tags: `token-makes:<token>` for a token the text makes (creates, equips, counts as or transforms into, for any hero) and `token-uses:<token>` for every other mention of it (destroy, control checks, counts, wager, steal, give); token cards get none, and a non-Draconic card that checks "if it is Draconic" also gets `token-uses:fealty` (owner decisions). Card roles: `card-role:<role>` for what the card is good for (see Card roles). |
| Role      | Your cards      | You                          | "disruption", "anti-aggro", "slow", "good vs. \[hero tag]"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Combined  | Your cards      | You, as a formula            | "Draconic Starters" = Draconic AND attack AND action AND go again (unconditional)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Core lock | Your cards      | You                          | `core`: never cut by a tag pick. A general rule's cut is skipped with an info flag; a hero-specific cut is skipped with a warning                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| Opponent  | Opponent heroes | You (v1)                     | "arcane-heavy", "aggro", "go-wide"; built in: "Go first", "Go second"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |

* Two opponent tags are built in, "Go first" and "Go second": always offered, on no hero until you add them. A hero
  has at most one (adding one removes the other) and they set your turn order against it (see Turn order). They can't
  be renamed; only these exact spellings are the built-ins.
* Opponent tags let one general rule cover many heroes. A new hero is covered by class/talent rules from day one, and by
  tag rules as soon as you tag it.
* The `core` lock can also be set by the import (every card no matchup touches) and by a review suggestion you
  accept; it stays a stored tag you can remove.
* Everything you set is per deck: role and combined tags, the `core` lock, opponent-hero tags and
  the statistic tag list.
* Tag names you type are kept exactly as typed ("Anti Aggro" and "anti-aggro" are two tags); only leading and trailing
  whitespace is trimmed, and a blank name is refused. A role tag can't be named `core` in any letter case (use the lock)
  or start like an inferred tag in any letter case (`pitch:`, `cost:`, `power:`, `defense:`, `type:`, `class:`,
  `talent:`, `kw:`, `kw-unconditional:`, `kw-conditional:`, `token-makes:`, `token-uses:`, `card-role:`). Opponent tags are a
  separate vocabulary: the same word as an opponent tag and a role tag never mixes. An opponent tag exists while a
  hero has it or a matchup targets it.
* Opponent tags can be renamed: the new name replaces the old one on heroes, in rule conditions and in
  the matchups that target the tag. Refused when the new name is already in use in that vocabulary.
* Deleting a role tag (taking it off its last card) drops it from the statistic list (see PDF output).
* A combined tag is a formula over the deck's other card tags: "all of" (AND) or "any of" (OR) up to 20 tags, any of
  which can be one bracketed group with its own AND or OR. It can hold other combined tags, never itself, also not
  through another one. There is no NOT, and `core` can't be used. Only the formula is stored: its cards follow the
  decklist, the card data and your role tags, and everywhere else it is a card tag like any other (ranking, rule lines,
  suggestions, statistics). Editing it changes matchups at once, like editing a role tag.
* A combined tag's name follows the rules of role tag names, has at most 100 characters and can't be a role tag of the
  deck. Renaming it follows into formulas, rule lines, its ranking and the statistic list; refused when the new name is
  in use or a formula or rule still names it. Deleting it is refused while a formula or rule uses it (the message says
  which). A new tag connects to formulas and rules that already name it.
* A role tag taken off its last card stays in the formulas that name it, matches nothing there and is shown as missing.
  A formula can't be given a tag the deck doesn't have.
* Opponent tags suggested from shared profiles are planned (see Suggested sideboard plans); v2 can add meta data.

### Card roles

What a card is good for, as inferred tags (`card-role:defensive`, shown as "defensive (card role)"). They are computed
from the card's other tags, reviewed phrases of its text and, for the few cards neither can tell, its name and pitch
(the table is `domain/card_roles.py`). They follow every card data update, work like any inferred tag, and are not the
role tags you type. Only cards that can be sideboarded have them, and most cards have none. The roles (owner decision):

| Role                      | Cards that                                                                                       |
|---------------------------|--------------------------------------------------------------------------------------------------|
| `defensive`               | block well (a defense reaction with 3 or more defense, any block card, any other card but equipment with 4 or more) or prevent damage (ward and quell too) |
| `evasive-damage`          | have or give dominate, overpower or intimidate, or limit how the opponent may block              |
| `anti-arcane`             | answer arcane damage: arcane barrier, spellvoid and other prevention of it (not ward)            |
| `card-advantage`          | draw you more cards than they cost: not a card that gives one up to draw one                     |
| `disrupt-hand`            | take cards from the opponent's hand (discard, banish, put back, made to defend)                  |
| `disrupt-arsenal`         | destroy, banish, freeze or remove a card in their arsenal                                        |
| `disrupt-resources`       | make them pay more: Frostbite, extra costs, "unless they pay", "they may pay"                    |
| `disrupt-equipment`       | destroy, freeze or weaken their equipment or weapons                                             |
| `disrupt-auras`           | remove or take their auras                                                                       |
| `disrupt-items`           | remove, empty or take their items                                                                |
| `disrupt-allies`          | destroy or freeze their allies                                                                   |
| `disrupt-go-again`        | take away go again                                                                               |
| `disrupt-plays`           | stop them from playing cards or attacking, or negate a card                                      |
| `punishes-draws-two`      | need the opponent to draw two or more cards in a turn                                            |
| `punishes-attacks-three`  | need the opponent to attack several times in a turn (two are enough today)                       |
| `punishes-go-again`       | need an attack with go again                                                                     |
| `punishes-pumped-attacks` | need an attack with more power than its base                                                     |
| `punishes-reactions`      | need the opponent to play or activate a reaction                                                 |

* An effect that only happens under a condition counts, and so does one on every hero.
* The names are stored in rules, formulas and statistic lists, so they stay; which cards a role covers may change.
* Rule suggestions don't name card roles yet (see Suggested sideboard plans).

## Rules engine \& live resolution

A matchup's configuration is the default configuration (main deck plus default loadout) with general rules applied in
your priority order, then hero-specific rules, then validation. The same inputs always produce the same output.

**Rule lines**

A rule is a list of lines. Each line adds or removes a count of one target: a card (name and pitch) or "cards tagged
X". Examples: "−2 Card A, +2 Card B", "−2 tagged slow, +2 tagged anti-aggro", "+1 Card A". The match-deck size changes
by the added counts minus the removed ones. Lines are kept in one order: removes first, then adds, each by target; the
order you typed them in is not kept. Rules:

* A card is on one side of a rule once, and never on both sides. A tag may be on both ("−2 slow, +2 slow" swaps
  match-deck cards for sideboard ones). A removed tag can't be `core` (in any letter case); adding `core` is fine.
* **Equipment and weapons** go in and out only as swaps. Every added equipment or weapon line names the removed line
  whose place it takes, and every removed one is replaced in full. Pairing is same kind only (equipment with equipment
  of the same zone, a weapon with a weapon, an off-hand or quiver with one); a modular item may also swap with any
  equipment piece whose slot it could fill, and the reverse. Filling an empty slot, emptying one, wearing a spare
  modular item or changing the size of a hands setup are not rules; so a rule that would need one can't be saved, and
  the Fabrary import leaves such a part out with a warning.
* Tag lines pick deck cards only. A rule may mix tag lines with equipment swaps; protection (below) works per line.

What the Fabrary matchup import creates: card lines and equipment swaps in one hero rule.

An equipment swap that takes a zone a worn modular item sits in always applies: the modular item moves to another free
zone, or drops out of the loadout with a Warning when none is free. The swaps of one rule apply one after the other, or
all at once when they only fit together. A protected modular item does not protect the zone
it sits in (owner decision 2026-11-20).

**Conditions and scope**

* General rules need a condition: opponent tags, classes/talents, listed opponents, or any mix ("vs. any arcane-heavy
  hero", "vs. Kano or Wizard (class)"). A hero matches when it has any one of them; its Essence counts like its own
  classes and talents ("vs. lightning" matches a hero with Essence of Lightning). Listed opponents are heroes and class,
  talent or tag matchups, never a matchup without a hero; renaming an opponent tag renames a listed tag matchup. A hero
  stays listed when its last plan is deleted, so a benched hero comes back as it was (owner decision). Each deck has
  one format, so rules have no format condition.
* Hero-specific rules apply to one opponent hero.
* Rules have a priority order within their scope: one order for the deck's general rules, and one per hero for its
  hero-specific rules (stored as each rule's priority). Rules that touch the same card or tag stack in that order and
  raise a stacking warning.
* Any rule can be switched off for one matchup without deleting it.

**Resolution order**

1. Start from the default configuration.
2. Collect the protected set: `core` cards; every card named by a hero-specific rule's card lines, where a
   named equipment piece also protects its zone, a weapon the hands and a modular item itself; and the ranked list of any tag a
   hero-specific rule's tag lines use, by side: a tag it removes from is protected only from general removes, and a tag
   it adds from only from general adds.
3. Apply general rules in priority order. A general rule whose deck lines name a protected card is skipped whole, with
   an info flag naming the rule, so it never quietly does nothing or half of its job; an equipment swap on a protected
   item is skipped as a pair. Tag picks choose only unprotected cards.
4. Apply hero-specific rules in priority order. A hero rule that removes a `core` card has its deck lines skipped with
   a warning; adding copies of a core card is allowed.
5. Validate and attach flags.

Every line is checked before it's applied, so nothing is ever undone later in the pass.

**Direct edits**

Instead of writing a rule you can set how many copies of a card one plan plays, or what it wears in a slot. The tool
keeps a hero-specific rule behind it that is on in that plan only.

* The plan's own number wins for that card only: no other card of the plan moves, and no other plan changes. A shared
  hero rule that touches the card is switched off in this plan, and what else it did goes into the plan's own rule.
* The same happens to a general rule that the edit would keep from running in full: its other swaps go into the own
  rule, and this plan no longer follows later edits of that general rule. A general rule is switched off in the plan
  only when no line can do it, as when the card is set back to the default the rule moves it away from (owner decision).
* If another rule of the plan then can't apply in full, the edit still holds and that rule raises its usual error.
* Setting a card back to what it would be without the edit removes its line; a rule without lines is deleted.
* Refused with the reason: more copies than the decklist holds, cutting a `core` card, an item of another slot.

**Sharing a swap**

One card's swap ("+2 Card X", counted from the default configuration) can be used in chosen matchups as one general
rule listing their heroes, a *shared swap*: one card line, a condition of listed opponents only (owner decisions).

* A shared swap with the same line is reused: its list becomes exactly the chosen heroes, and one left without a hero
  is deleted. A listed hero's unchosen plans have it switched off.
* The chosen plans lose their hero lines of the card, so the shared swap is not skipped there; a hero rule also on in
  an unchosen plan stays for those, and the chosen plans get a copy without the line.
* In the chosen plans, the card's other shared swaps stop (the hero leaves the list when all its plans are chosen,
  else the rule is switched off there), and so do the other general rules naming the card.
* Refused with the reason: more copies than the decklist holds, cutting a `core` card, a matchup without a hero, and a
  plan whose own tag line would still keep the card from the shared swap.
* Deck cards only; a hero's own edit of the card later overrides just that swap.

**The all-matchups grid**

The Matchups tab has a second view, "All matchups" (a switch beside "One matchup"): the deck's cards down the side, one
column per hero plan (variants are columns of their own; archived, class, talent, tag and heroless plans are none).
A cell shows the plan's change from the default; names and heroes stay in view while scrolling. A column's portrait and
name open its matchup; going back returns to the same place in the grid.

* A cell opens a stepper (− / count / +) that makes a direct edit of that plan. The keyboard: arrows, Home and End move,
  `+` and `−` change the count, Escape closes the stepper.
* "Use in more matchups" (grid cell stepper and the single-matchup editor, on a card with a change) picks matchups, or
  every hero of a class, talent or tag the column heroes have, and shares the swap with them. The screens never use
  the word rule.
* A cell whose plan reads a shared swap is marked and names its heroes. Changing it asks "Here only" (a direct
  edit) or "Everywhere" (the swap is shared again with the new count in the plans it is on in, archived ones too);
  at the default count only "Here only" is offered. The answer holds while the stepper stays open.
* The Equipment section, between the sideboard and the main deck, has one row per slot of the loadout (each hand item its
  own; a slot neither the default nor any plan fills has none). A cell is empty when the plan wears the default, else it
  names the item. An empty slot can't be filled here.
* An equipment cell opens a picker with the items the matchup editor offers for that slot (Enter opens it, Escape closes
  it). A choice is a direct edit of that plan, and choosing the default undoes it. Equipment swaps are not shared.

**How tag lines pick cards**

* Every tag, inferred or role, has a ranked card list you can reorder. New cards join at the bottom, several at once in
  alphabetical order; a card that leaves and returns counts as new.
* Cutting "−N tagged X" walks the ranking and cuts one copy per card, cycling back to the top if N is larger than the
  number of cards. So "−2 slow" cuts one copy each of your two top-ranked slow cards. A rule can be set to *concentrate*
  instead, cutting every copy of the top card before moving on.
* Adding "+N tagged Y" walks the ranking of sideboard cards the same way, in ranking order only; the same name at
  different pitches is separate ranked cards.
* If not enough cards qualify, the rule applies as far as it can and raises an error.

**Flags**

| Level   | Examples                                                                                                                                                                                                                                              | Effect                                                                                                  |
|---------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|
| Error   | Match deck under 60 in CC or LL or not 40 in SAGE; over a copy limit; more than 1 copy of a restricted card; illegal or banned card; loadout over its slots; a rule that can't fully apply; an opponent hero not legal or banned in the deck's format | Blocks Ready until fixed                                                                                |
| Warning | Over 60 in CC or LL; rules stacking on one card or tag; going first or second against the opponent's tag; a skipped cut of a core card                                                                                                                | Blocks Ready until fixed or acknowledged. An acknowledgment holds until the condition behind it changes |
| Info    | Suggestions (rules, new sideboard cards); a general rule action skipped in this matchup; an enabled color's count changed by at least its threshold (owner decision)                                                                                  | Never blocks                                                                                            |

* **Acknowledge in all matchups**, on an open warning that other matchups have too, names them, asks first and then
  acknowledges the warnings of the same kind (whatever the card or counts, owner decision) in every matchup that isn't
  archived. It happens once: matchups created later are not acknowledged. Errors can't be acknowledged, and stacking
  warnings are acknowledged per pair of rules.
* A matchup marked as fat deck (CC and LL; the Fabrary import marks one over 60 cards) has the over-60 warning
  acknowledged.
* Deck-level checks (decklist over the maximum is an error; below it is a warning) show on the deck, not on each
  matchup.
* A stacking warning is acknowledged per pair of rules: once acknowledged, it stays quiet in every matchup where that
  pair overlaps. This is the exception to "an acknowledgment holds until the condition behind it changes": editing
  either rule keeps it. It holds until one of the two rules is deleted or you withdraw it.

**Validation**

* Match-deck size for the format.
* Copy limits by name and pitch: 3 in CC and LL, 2 in SAGE, 1 for Legendary cards.
* Restricted cards (LL): 1 copy per name, all colors together.
* Every card brought in comes from the sideboard, every card cut is in the current match deck, and no count exceeds the
  decklist.
* Loadout: at most one item per head, chest, arms and legs; hands hold one two-handed weapon or up to two one-handed or
  off-hand items; only items in the decklist.
* Legality and bans in the deck's format.
* Pitch counts against the default configuration: an enabled color (see "Pitch count flag (app setting)") adds an Info flag when its
  card count in the match deck differs, up or down, by at least its threshold. One combined flag lists every
  triggering color with its counts before and after; white and purple never raise it.

## Change handling

Every sync is staged and reviewed **by outcome** (card-database updates are not: they apply at once, see Meta
shifts). The tool resolves every matchup twice, against the last approved state and against the new one, and every
matchup whose resolved deck or loadout would change goes into the **review**, whatever caused it: a moved card, a
sideboard change, a ranking change that shifts a tag pick, or a rule that can now apply fully (flags alone never put
a matchup there). Until you finish the
review, matchups and the PDF keep using the last approved state, and the deck shows "review pending". Breaks get flags
with fixes.

**Breaks: rules that no longer resolve**

A rule breaks when a card it names is cut from the decklist, is not legal or banned in the deck's format, or the rule
asks for more copies than the decklist holds in all zones together (a move between zones is no break; tag lines name
no card). The review lists only the rules this sync newly breaks: a rule already broken before it is not listed, even
when it gets worse. A broken rule alone never opens a review; its matchups keep their error flags.

| Deck change                       | What breaks                                  | Fixes offered, in this order                     |
|-----------------------------------|----------------------------------------------|--------------------------------------------------|
| Card cut from the decklist        | Rules naming it                              | Two best replacements; drop the rule             |
| Copy count reduced                | Rules asking for more copies than exist      | Clamp; fill the gap with the best card; drop     |
| Card illegal in a new format      | The card is illegal in the deck and in rules | Two best replacements; drop the rule             |

* **Clamp** asks only for the copies left. Both sides of an equipment swap shrink together, so it stays balanced; for
  deck lines only the short card's line is lowered.
* **Replacements** rank by shared role tags, then shared card keywords, then same pitch (white included), then same
  card type. A card brought in is replaced from the sideboard, a card cut from the main deck (never a `core` card); an
  equipment or weapon replacement keeps the swap valid (same kind, or the modular crossing). A replacement holds every
  copy it takes over.
* A fix that would still not apply is left out (e.g. a clamp when the copies left sit in the other zone).

**Apply or Ignore**

The review lists each cause (a moved card, an added card, and so on) with the matchups it affects and each
matchup's before and after. For each cause you choose, for all its matchups at once or one by one:

* **Apply:** the change flows through your rules. This is the usual choice for cards you added or cut on purpose.
* **Ignore:** the matchup keeps what that cause would have changed. Other causes still apply as you chose them.

| Cause                                                                                              | Default choice |
|----------------------------------------------------------------------------------------------------|----------------|
| Deck cards moved main → side or side → main, including partial moves (3 main → 2 main + 1 side)    | Ignore         |
| Card added to or cut from the main deck, or a main-deck count changed                              | Apply          |
| Default loadout changed: any main-deck equipment change or move, or another saved loadout choice   | Apply          |
| Sideboard or ranking change that shifts a tag pick                                                 | Ignore         |
| Card banned, made illegal or restricted over its limit, removed by the sync                        | Apply only     |

A sideboard equipment change outside "Default loadout changed" is a sideboard change. **Removed** (the last row) means
the sync cuts, reduces or moves out of main a card not legal or banned in the deck's new format, or reduces a
restricted card that was over its limit; removed main-deck equipment stays in "Default loadout changed".

A matchup no cause changes on its own (applied to the old state) is listed under each cause it needs (taking that
cause out of the new state changes it), and if there is none, under every cause.

**When Ignore isn't offered.** If a matchup's old result needs a card the new decklist can't give (cut, too few
copies left, banned or made illegal), that card's causes are Apply only for that matchup. Its other causes can still
be ignored. Rules naming the card show in the breaks table when the sync newly breaks them. A change of the default
loadout that a matchup could keep only with an unpaired loadout form (a slot filled or emptied, a hands setup of
another size) makes every cause of that matchup Apply only, since a rule can't express it.

**How Ignore works**

1. The target is the matchup resolved against the new state with every ignored cause undone; causes set to Apply stay
   applied.
2. Every rule in that matchup whose result differs from the target is switched off there and replaced by plain card
   lines that reproduce the target result. For a tag line, that means its picks in the target.
3. Any remaining difference from the new default is frozen as card lines (a loadout difference as equipment swaps),
   in one new hero rule that runs last. If switching the rules off already gives the target, no
   rule is added.
4. The tool re-resolves and compares, repeating steps 2 and 3 for rules that still differ. The loop stops when the deck
   matches the target, or when a pass after the first switches off no new rule. In the second case the matchup gets an
   error and stays in the review.

So Ignore's promise, that the causes you ignored don't change the deck, is enforced by the tool on every review, not
just checked in tests. Freezing writes plain card lines, which is a deliberate compromise on "store intent"; afterwards,
the suggestion engine offers to fold frozen rules back into tag rules where a pattern fits.

**Core suggestions.** The review also suggests core changes, computed on what finishing the review writes (Ignore
  results included): a main-deck card that became untouched or is new (suggested `core`) and a `core` card a
  matchup now boards in (suggested not core). They are one list of `core` buttons, as on the deck page (filled means
  core), preset to the suggestion; Finish review writes the buttons' states. A sync that would be saved at once but has
  a suggestion becomes a review that shows only this list. Nothing changes before Finish review.

**Open loadout picks.** When a sync the import did not pick for (nothing fits; see Editing the loadout) or an edit
leaves a default-loadout slot open (and the saved deck needed no pick), it is stored as pending without a review. The
web app doesn't offer the pick (owner decision): the pending sync can only be discarded, and the Review page says so. A
saved deck that already needs a pick has nothing to compare against, so a sync of it applies at once.

**Additions**

A new sideboard card that changes no matchup skips the review; the tool only suggests matchups where its tags match
existing rules.

* **New** is a card that was in no zone of the deck before the sync and is in the sideboard after it, held by no
  matchup in the saved result (also after a review; a card that Ignore kept out counts).
* **Matching:** an enabled rule applying to the matchup has an added tag line whose tag the card has (role or
  inferred), or brings in a named card sharing a role tag with it (inferred tags don't count there). For new equipment
  and weapons: an added equipment or weapon line naming an item that shares a role tag, where the new item can take
  its place.
* **Where:** a box on the deck's Matchups tab (card, matchups, why) and an Info flag on those matchup pages. A
  matchup whose deck already holds the card or whose hero rules name it is not suggested.
* The box links to each matchup, whose editor takes the card; nothing changes until you do. **Dismiss** drops the
  card (in the box) or hides it for that matchup (on its page). A suggestion also goes when the card leaves the
  sideboard.

## Rule suggestions from observed patterns

The tool looks across your hero-specific card lines (added and removed counts, netted per card and plan; a
hero counts once however many of its plans show the swap) for repeated patterns and offers to turn them into general rules, so imported or hand-made plans gradually become
reusable. A shared swap counts like a hero line in the plans of the heroes it lists where it is on, unless a hero
rule of the plan names its card; other rules that list heroes are not read (absorbing one would drop its other lines).

* **Shared opponent tag:** "You bring in Card X against all 4 heroes tagged arcane-heavy. Make it a general rule for
  arcane-heavy?"
* **Shared card tag:** "Every aggro matchup cuts 2 cards tagged slow. Replace those 5 hero rules' lines with one tag rule?"
  Of the tags the cards brought in share, the one on the most cards is offered; on equal counts a combined tag comes
  first (owner decision), then the name decides.
* **Suggest a missing tag:** "Card X is brought in against Heroes A, B and C, which share no tag. Tag them together?"
  Not offered when one shared swap bringing the card in, of any count, already lists and reaches them all (owner
  decision).
* **Repeated swap:** "You bring in 2 X in 8 matchups. Make it one rule?" or "You take out 1 Y in 6 matchups. Make
  it one rule?": at least 3 heroes bring in (or cut) the same count of a card, with or without a shared tag. It makes
  one shared swap listing those heroes. Not offered when one shared swap of the card, side and count already lists
  and reaches them all, nor when a shared-opponent-tag suggestion of the card has the same heroes (owner decision).

An accepted rule goes last in the general order, carries the smallest count of the pattern and replaces the
hero-specific swaps it was built from; a hero rule left empty is deleted. A shared swap it absorbs is switched off in
the accepting plans, and a hero leaves its list once all its plans have it off; a shared swap left without a hero is
deleted (owner decision).

A suggestion can change matchups that weren't part of the pattern: tagging heroes with a tag you already use pulls
them into its rules, and the other heroes with that tag get the new rule. Before applying, the tool previews every
matchup whose deck or loadout would change or that would get a new error or warning, with the Out and In lines, the
match-deck size and the new flags. For each, you choose: accept the change, or keep the matchup as it is by switching
the new rule (and any newly reached tag rule) off there. A hero with more copies swapped than the rule covers starts
on keep. A hero where another of its rules (or the core lock) would still protect a swapped card keeps its rules and
gets the new rule switched off. Nothing is saved before you apply, and a preview that no longer matches the deck is
refused.

The preview lists every affected plan, each accepted or kept on its own; a plan of a pattern hero without the swap
starts on keep. A hero rule that accepted and kept plans share stays as it is for the kept ones, and the accepted
ones get a copy without the moved swaps.

A missing-tag and a repeated-swap suggestion bringing in the same card against the same heroes are one entry with
both ways, "as one rule" and "with a new tag", and one Dismiss. A changed count or hero brings both back; a way
dismissed before the two merged stays away (owner decision).

The Matchups tab's Shared rules view lists all suggestions, the deck's general rules in their order (change whom a
rule applies to and each line's count, reorder, delete, switch off per matchup) and the opponent groups. A matchup
page has one line under its header, closed at first, saying how many suggestions include its opponent. You accept one
by applying its preview. A dismissal is remembered in the browser; the suggestion comes back when its pattern changes
(owner decision).

## Suggested sideboard plans

Planned (M7 and later), not built. The other sections describe the app as it is; the issue that builds a part updates
them. The app suggests plans to a player new to a hero: a rough draft for matchups that have no plan, and a few ideas
on plans that exist. Both come from one **playbook**, which combines the deck's cards, the roles of the cards and a
profile of each opponent. Every choice in this section is an owner decision; "Known limits" lists what is still open.

**Two moments**

* **Drafting** fills matchups that have no plan:
  * "Draft sideboard plans" on a deck with no matchups drafts all its Not started heroes; "Draft a plan" drafts one Not
    started hero.
  * The first import asks once: "Draft plans for your N matchups?", N being the heroes in Not started. The answer is
    kept as a setting and later imports follow it. The buttons stay, whatever the answer.
* **Ideas** help with plans that exist:
  * In the sync review, each added card has an optional "Also bring it in against" list of matchups, off until ticked. A
    cut card gets replacements ranked by the playbook.
  * A plan shows at most three ideas, and only those above a confidence bar. The confidence is shown in words ("likely",
    "worth a try"), never as a number.
  * An idea never touches a card the player moved by hand in that plan.
  * A dismissed idea stays away until the deck or the opponent's profile changes. A setting turns ideas off.

**Rule scope.** Generated rules are general rules whose condition lists only the drafted heroes, never a tag, class or
talent, so plans made by hand never change. Before anything is saved, a preview shows every matchup a generated rule
touches.

**Draft state.** A matchup has a stored draft flag, separate from its status (Ready, Needs attention, Archived). A draft
doesn't print. Its Keep button ends the draft state, and the matchup then prints like any other. Existing library files
can't get a new column, so the flag is a table of its own (`docs/README.md` "Database").

**Reasons.** Each reason is one rule, and the reason is the rule's name (at most 60 characters), such as "Arcane barrier
against their arcane damage". The rule JSON and its version stay as they are.

**Card roles** (built, see Tags). What a card is good for (disruption, evasive damage, an answer to a mechanic) is a
computed tag from a reviewed table in `domain/`. These tags are inferred tags under a prefix of their own, recomputed on
every card data update like the others. They are not the player's role tags: those are typed by hand and never written
by the app.

**Opponent profiles.** One shared file inside the app package (`domain/opponent_profiles.toml`, already built with its
loader) holds a profile per format and hero:

* its archetype tags (a hero may have two);
* its styles, the most common one being the default;
* the mechanics it relies on;
* the disruption it is weak to, and the disruption it ignores;
* the threats it struggles to answer;
* what it does that cards can punish, like drawing two or more cards in a turn.

Each deck sees the archetype tags as suggested opponent tags and accepts or overrides them. Until accepted, a suggested
tag is no tag of the deck: no rule condition matches it and no tag matchup covers the hero. An override counts for that
deck only and wins over the profile in the playbook.

A suggested tag is compared with the deck's opponent tags ignoring letter case, although typed tags stay case-sensitive.
If the player already uses "Aggro", a profile's "aggro" is that tag: a hero that has it gets no suggestion, and
accepting it on another hero adds "Aggro", never a second spelling. If the deck has several spellings, the profile's own
spelling wins, then the one on the most heroes, then the first by name. The player's tags are never renamed or merged.

**Rule families.** The playbook covers these, each scored on its own:

| Family                    | What it decides                                                                                                 |
|---------------------------|-----------------------------------------------------------------------------------------------------------------|
| Disruption                | Bring in disruption that only some heroes feel, and cut it against those that ignore it                         |
| Threats                   | Bring in proactive threats the opponent's class can't answer well                                               |
| Answers                   | Bring in answers to a mechanic the opponent relies on                                                           |
| Cards their plan turns on | Bring in cards that are good only because of what the opponent's own plan does                                  |
| Baseline counts           | Counts that depend on the deck's own baseline: what it already plays by default                                 |
| Deck size                 | How many cards the match deck has                                                                               |
| Pace                      | How defensive to be: the opponent's pace against the deck's own shifts a defense budget from the deck's default |

**Formats.** Classic Constructed only at first.

**Known limits.** The generator issues settle these:

* **Tag lines** name one tag and have no ranges or combinations ("power 6 or more"). A combined tag can spell one out
  ("power 6 OR power 7 OR ..."), but it is stored in the deck among the player's own tags. Still open: whether the
  playbook may create one, or writes card lines instead.
* **Rankings.** A tag line picks cards by the deck's stored ranking, which starts in alphabetical order. The generator
  must not rewrite it, so a tag line may cut another card than the playbook would.
* **Equipment** moves only as named swaps, and emptying a slot isn't a rule.
* **Deck size.** Every matchup has to come out at a legal size (at least 60 in Classic Constructed, where more is a
  warning; exactly 40 in Silver Age), although each reason is a rule of its own. A rule that is switched off, or skipped
  because a card it names is `core` or named by a hero rule, takes its part of the balance with it.
* **Stacking.** Two reasons that touch the same card or tag raise a stacking warning, which keeps the matchup from
  being Ready until it is acknowledged.
* **Shared swaps.** A generated rule with a single card line has the form of a shared swap, so the grid, "Use in more
  matchups" and the rule suggestions would treat it as the player's own. Nothing in a rule says that it was generated.
* **All plans of a hero.** A listed hero's rule is on in every plan of that hero, also in one the player adds after the
  draft, and the hero stays listed after its last plan is deleted.
* **Styles.** A style is hero rules turned on in one named plan only, since a general rule can't tell a hero's plans
  apart. Going first and Going second plans interact with the pace family, because turn order changes the pace.
* **Sideboard additions.** A sync that only adds sideboard cards usually changes no matchup and skips the review, where
  "Also bring it in against" is shown.

**Data.** The playbook is scored, and its weights fitted, on real plans from public Fabrary decks
(`docs/fabrary.md` "Collecting public decks"), on the owner's own decks, on volunteered registration
pdfs and on published guides. They are kept in a private scoring set (`docs/README.md` "Scoring set"), a fifth of it
held back for final scores. `just score-plans` scores a generator on it and three baselines to beat: change nothing, a
random sideboard card, and what most similar decks do.

## Meta shifts

Meta shifts reach the tool through card-database updates, which apply to every deck at once.

**Card-database updates**

* The web app's Settings panel (top bar) holds the card data version and "Update card data": a progress bar while it
  runs (one update at a time, kept when the panel closes), then the summary below, kept in the panel until dismissed;
  an update that flagged no deck shows a short message that fades after 10 seconds while the panel is open. Its About
  dialog shows Legend Story Studios' third-party notice word for word and the icon credits, and never a FaB or LSS
  logo.

* Each download is a card-data version. Each deck records the version it resolves against, and every update moves
  all decks to the new one.
* You fetch an update with the fetch script or the app's button. Newly fetched data is applied to every deck, by the
  script and when the app starts, with no review. Moving a deck doesn't change its last-modified time. A failed fetch
  keeps the data on disk and the decks unchanged.
* A card that is missing or renamed in the new data shows as an error on its deck.
* A short summary follows: new heroes, newly banned, unbanned, newly legal and no longer legal cards per format, new
  Living Legends, the number of new cards, cards gone from the data, and the newly flagged decks (a deck-check error
  or warning the deck didn't have before, or a matchup that was Ready and no longer is); the other decks are named in
  one line. A second update before you dismiss it merges into the same summary. With a newly flagged deck (also one
  from an earlier, undismissed update) the summary stays until you dismiss it; with none, the app shows a short
  message once, which fades after 10 seconds, and removes the summary.

| Trigger                                            | What the tool does                                                                                                                                                                                                                                                                                   |
|----------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| New set released                                   | New heroes are listed in Not started, or in Unreleased until their release date. Once a matchup exists, class/talent rules apply immediately and tag rules apply as soon as you tag the hero. New sideboard cards can be suggested for matchups via tag matches. |
| Card banned                                        | Flagged in your decklist and in every rule naming it, with tag-matched replacements suggested. Bans are per format.                                                                                                                                                                                  |
| CC: hero hits Living Legend, or is banned outright | Archiving suggested (automatic with the app setting), never deleted. Restored automatically if the hero becomes legal again.                                                                                                                                                                                               |
| SAGE: hero sits out a season                       | Archiving suggested for that season (automatic with the app setting) and restored automatically when the hero returns. In Silver Age, community votes and a development pick remove some heroes for one season ([StarCityGames](https://articles.starcitygames.com/?p=189903)).                                          |

Legality and bans are built at setup, with the card data, from Legend Story Studios' card legality policy pages
(Living Legends, ban lists, the Living Legend restricted list, benched heroes, special use promos) and card rarities; release dates come from the
official card vault's products list, and unreleased cards are legal with a warning until their release date
(`docs/card_data.md`). A short list in code also excludes Pit-Fighter, Adjudicator and Merchant heroes and some
promos the pages don't name. A small hand-maintained override file, local to your machine
(`data/legality_overrides.toml`), fills any gap and wins over the built legality.

## Turn order

Every matchup has a turn order: go first, go second or no preference.

* A deck-level default (e.g. "prefer second") applies to any matchup that has no choice of its own and whose
  opponent has no turn-order tag.
* The opponent's "Go first" or "Go second" tag overrides the deck default.
* A per-matchup choice always wins. Going first or second against the opponent's tag gives the matchup a Warning, which
  you can acknowledge; it comes back when the choice or the tag changes. "No preference" never warns.
* "No preference" can be the deck default or a matchup's choice. There is no "No preference" opponent tag.
* A going first or going second plan has no choice of its own. It shows which order you prefer against the hero: the
  plain matchup's choice, else the opponent's tag, else the deck default.

## PDF output

The PDF is read between games, after you know the opponent's hero, so it is laid out for finding a hero fast and reading
the swaps at a glance. It always includes every Ready and Needs attention matchup, including those against a hero not
legal or banned in the deck's format or missing from the card data and those without a hero; only Archived matchups are
left out, and nothing is dropped to save space.

**Each matchup shows**, in this order

* Opponent hero's name per "Hero names" as the heading, matchups sorted alphabetically by it, a hero's plans after one another and named as in the lists. A class or tag matchup sorts among them by its name, followed by its marker ("class", "talent", "tag"). A Needs attention
  matchup has a NEEDS ATTENTION marker after the name (an option, on by default).
* Turn order (Go First / Go Second / No Preference; on a going first or going second plan the preferred one, as
  "Prefer: Go First"), and the match-deck size ("Deck 60") of every matchup, counted as in the app.
* The match deck statistics, when the deck has any (see below).
* The changes, one per line, each starting with + or − (no "In" / "Out" labels): added equipment and weapons, added
  cards, a small separator (only when there are both added and removed lines), removed equipment and weapons, removed
  cards. Every line shows its count. Equipment and weapons are listed weapons first, then off-hand, quiver, head,
  chest, arms, legs and zone-less Modular equipment, each by name (the web app uses the same order); they show
  their icon after the name (and pitch); deck equipment is listed with the cards, with its icon. Icons are as large as
  the text, never under 11 pt. A matchup without changes says "No changes". The separator spans 75% of the column.
* The note, as typed.

**Layout.** The PDF prints each matchup's note. The defaults are 3 columns and an 8 pt font size. The text prints at
the font size set; it never shrinks to save pages (owner decision). Matchups flow in columns, as many per page as fit.
There is no page limit, and text is never cut off.

* **Keeping matchups together.** A matchup moves whole to the next column or page. Only one longer than a whole column
  splits: it fills the rest of the current column and continues in the next.

Pitch is printed as words, as small colored dots (one for red, two for yellow, three for blue, four for purple), or as
one larger colored dot with the pitch number in it, which still reads on a greyscale print (owner decision). Cards
without pitch print none. Each page has a small footer with the deck name, your hero (named per
"Hero names"), the print date and page numbers (it can be switched off).

Adjustable settings: font size, column count, margins, page size (Letter, the default, or A4),
which fields appear, pitch display, the NEEDS ATTENTION marker and the footer.

**Match deck statistics.** Each deck has one list of tags to print statistics for, in your own order, used by every
matchup.

* Any tag of the deck can be picked: inferred, your own (combined ones too) or `core`. With a list, every matchup prints it as one wrapping
  line, entries joined with " · ", directly below its turn-order line (below the heading when that line is hidden).
  With an empty list nothing is added.
* A tag prints the number of copies in that matchup's match deck that have it (deck cards only) and their share of that
  match deck's size, rounded to the nearest whole percent, halves up: "go again: 18 (30%)".
* Arcane barrier (`kw:arcane-barrier`) and spellvoid (`kw:spellvoid`) print the total of those values over the
  matchup's equipped loadout, without a percentage: "arcane barrier: 3". Spare equipment, the hero and match-deck
  cards never count. An X that can't be resolved is printed like "2+X". A conditional value (e.g. Arcanite Skullcap's
  Arcane Barrier 3) is counted in full, as if its condition holds. Their numbered forms (`kw:arcane-barrier-1`,
  `kw:spellvoid-x`) can't be picked.
* An inferred tag that no card of the deck has any more (after a sync) stays in the list and prints "0 (0%)" (a total
  prints "0") until you remove it.
* Labels: pitch prints as red, yellow, blue, purple or "no pitch"; `cost:`, `power:` and `defense:` tags like "cost 0"
  (`defense:none` as "no defense"); type, class, talent and keyword tags as the value with spaces for hyphens
  ("attack", "go again", "ward X"), except "Demi-Hero" and "off-hand"; the way tags as "go again (unconditional)" and
  "go again (conditional)". The app shows these labels wherever it shows a tag (rules, rankings, suggestions); an
  inferred label equal to a role tag name of the deck adds its tag ("red (pitch:1)"). `core` and your own tags print
  as typed.

**Export from the app.** "Download PDF" beside a deck's tabs, on every deck page, is the only download button (owner
decision). It downloads without leaving the page, with the print settings on screen (a change not saved yet is saved
first), and shows that it is working. When nothing can print it is disabled and its tooltip says why; when the PDF
libraries can't load it opens the Print tab; a failed download shows its reason in a box under the button.

The Print tab holds the settings: page size and footer, with font size,
columns (1-4), margins and the printed fields under "Layout". Settings are saved, with "Reset to defaults". "Match deck
statistics" picks the deck's statistic tags and their order (saved at once; "Reset to defaults" leaves them). Pitch
display and "Print NEEDS ATTENTION" are part of the saved layout (owner decision: not app-wide; a layout saved before
starts from words and the marker on). The page shows no page count or font size (owner decision).

**The Print tab.** It shows every setting above beside a preview of the real PDF, made
from the settings on screen a moment after the last change (the old preview stays until the new one is ready), with the
statistics list. Settings save at once. It says how many matchups print and how many are
archived (only archived ones are left out); it explains when nothing can print and, when the PDF libraries can't load,
what is missing and how to fix it.

## Tech stack \& architecture

Build the engine as a standalone Python library, put a local FastAPI API on it and a React web app on that; a hosted
version can come later without touching the engine.

\[embedded content: architecture · inputs, core library, outputs]

The UI both reads and edits the library (tags, rules, notes); the PDF renderer only reads resolved matchups.

| Piece     | Choice                                    | Why                                                                                                   |
|-----------|-------------------------------------------|-------------------------------------------------------------------------------------------------------|
| Language  | Python                                    | Your strongest language; fine for rule logic                                                          |
| Storage   | SQLite                                    | One file, easy to back up, no server. Accessed through SQLModel; the models are the schema, with no migrations until a release needs them: opening an older library only adds tables that are new since |
| UI        | React (TypeScript, Vite, Mantine) over FastAPI | A real app UI for one local user; the engine stays Python behind a small API                     |
| PDF       | Jinja2 HTML templates + WeasyPrint        | Text flows across pages instead of being cut; layouts are editable CSS                                |
| Import    | Fabrary text and decklist registration pdfs              | Fabrary's API rejects non-browser clients (see Fabrary integration)                                   |
| HTTP      | httpx                                     | Card data and card-vault fetch scripts                                                                |
| Card data | Official card vault CSV (cardvault.fabtcg.com) | LSS's own data, downloaded at setup (owner decision 2026-11-15)                                  |
| Tests     | pytest with saved Fabrary export fixtures | Importer and engine testable offline                                                                  |

## Dev toolchain

PyCharm with uv, ruff, pyrefly, prek, pytest and pytest-cov covers editing, environments, linting, typing, hooks and
tests. The additions below target this project's two riskiest parts: undocumented import formats and a rules engine
whose output has to stay correct.

**Core toolchain**

| Tool                     | Role                                                | Notes                                                                            |
|--------------------------|-----------------------------------------------------|----------------------------------------------------------------------------------|
| PyCharm                  | IDE                                                 | Point its interpreter at the uv-managed `.venv`                                  |
| uv                       | Python version, dependencies, virtual env, lockfile | `uv run` for every command, so local, hooks and CI match                         |
| ruff                     | Linting and formatting                              | One config in `pyproject.toml`                                                   |
| pyrefly                  | Type checking                                       | Run on save in the IDE and in hooks                                              |
| just                     | Dev commands                                        | `justfile` recipes wrap the run, test, card data, update and setup commands      |
| prek                     | Git hooks                                           | Runs ruff, pyrefly and typos before each commit                                  |
| pytest + pytest-cov      | Tests and coverage                                  | Keep coverage high on the engine and validator; the UI matters less              |
| SQLModel                 | Typed tables                                        | Saved sideboard state is typed, and an existing library file is checked against the models |

**Recommended additions**

| Tool           | Why it fits this project                                                                                                                                                                                                                                                                                     |
|----------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| pydantic       | Validates parsed Fabrary exports and card-database JSON on the way in, so a format change fails loudly at import instead of deep in the engine                                                                                                                                                               |
| hypothesis     | Property-based tests for per-rule invariants: fully applied lines change the match-deck size by exactly their added minus removed counts; tag picks never choose protected cards; loadouts never exceed their slots; Ignore either reaches its target deck or raises an error   |
| syrupy         | Snapshot tests for resolved matchups and for the rendered PDF HTML, so layout or logic changes show up as reviewable diffs                                                                                                                                                                                   |
| GitHub Actions | Runs the same prek hooks and tests on every push                                                                                                                                                                                                                                                             |

**Optional**

* `typos` as a prek hook, for spelling mistakes in code and notes templates.
* A small script (`scripts/render_sample_pdfs.py`) that renders sample PDFs, with pitch as words, dots and numbers, from a
  fixture deck, for eyeballing layout changes.

## Fabrary integration

**Reading: exports, not the API.** The discovery spike (2026-11-12) found that one GraphQL
request returns the whole deck, sideboard and matchups, but a firewall rejects it from anything other than a browser on
fabrary.net. Getting around that would mean impersonating the website, so v1 reads Fabrary's exports instead:

* **Card list txt:** deck name, format, hero, the decklist (main and sideboard merged) and the deck link.
* **Decklist registration pdf:** the hero, the decklist (merged too) and every matchup's changes relative to the default, turn order,
  match-deck size and notes; no deck name, format or link. Used for the matchup import and to infer main vs
  sideboard. Either export alone is enough for an import or a sync.

**Risks and mitigations**

* The export formats are undocumented and can change without notice. Keep the parsers in one small module, fail with a
  clear message naming the line or page, and test against saved real exports.
* Decklist registration pdfs carry personal data on page 1 (name, GEM ID, pronouns). The importer ignores it and never stores it; test
  fixtures are redacted.
* Fabrary's developer lists Bluesky, Discord and email contacts. Asking could get API access later, which would allow a
  one-click live sync; for now there is no request (owner decision, 2026-11-13).

**Writing back to Fabrary**

* Needs your logged-in session token and Fabrary's write endpoints, and a bug could overwrite real deck data.
* Probably not something to do without the developer's blessing.
* The real benefit: Talishar loads sideboards from Fabrary matchups, so pushing resolved plans back would carry them
  into online play.
* Recommendation: leave it out of v1 (no request to the developer for now, see above), and if it ever gets built, push
  only the resolved in/out lists, with a confirmation step.

## Roadmap

v1 is split into milestones, each usable on its own. M1 to M3 cover CC only; M4 adds Silver Age and Living Legend. From M1 until M5,
re-syncs show a decklist diff and a warning, and once you confirm, plans follow the new decklist; the outcome-based
review arrives in M5.

| Milestone          | Includes                                                                                                                                                                                                                                                          | Usable result                                                             |
|--------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------|
| M1 Foundations     | Pinned card database, Fabrary deck import from the card list txt, the decklist registration pdf or both (main/sideboard inferred from the decklist registration pdf), deck store, CC decklist validation                                                          | Decks load and validate                                                   |
| M2 Matchups        | All rule types, tags and rankings, core lock, resolution, flags with acknowledge, turn order, statuses, Fabrary matchup import (decklist registration pdf) as rule lines                                                                             | Plans can be built and checked in the UI                                  |
| M3 PDF             | Full-notes and compact versions, shrink-to-fit                                                                                                                                                                                                                    | First tournament use                                                      |
| M4 Silver Age      | SAGE and Living Legend format rules, copy limits and legality checks (an illegal hero's matchup is flagged)                                                                                                                                                       | SAGE and LL decks supported; archiving and season sit-outs arrived with M5 (#33) |
| M5 Change handling | Outcome-based review for syncs with Apply and Ignore, breaks and fixes, archiving suggestions for Living Legend, bans and SAGE season sit-outs                                                                                             | Deck edits and meta shifts are cheap                                      |
| M6 Suggestions     | Rule suggestions from patterns (including after import), turn-order suggestions                                                                                                                                                                                   | Plans get smarter over time                                               |
| M7 Suggested plans | Groundwork for drafted plans and ideas (see Suggested sideboard plans): the decisions, opponent profiles, computed card roles, a collection of public Fabrary decks, a set of real plans and a script that scores against them; the generator and its screens follow   | A measured baseline to build the generator against                        |
| v2                 | Meta data from fablazing to suggest sideboard inclusions, and opponent tags beyond those of the opponent profiles (see Suggested sideboard plans); fabtcg.com import                                                                                              |                                                                           |
| Later              | Sharing with other players; a hosted web app (FastAPI or Django); live Fabrary sync and writing back to Fabrary if the developer agrees |                                                                           |

## Open questions

* \[x] What exactly does Fabrary's API return for matchups: are notes and loadout changes included?
  Yes to both: notes come with each matchup, and equipment changes are ordinary
  per-matchup card counts. The API is firewalled against non-browser clients, so the tool reads the decklist registration pdf,
  which carries the same changes (as +/− lines against the default), turn order, size and notes.
* \[x] Does the card database track Silver Age legality, bans and season sit-outs, or is an override file needed?
  The community data set does, but lags behind (v8.2.0 has the SAGE heroes backwards). Since the legality build,
  legality and bans for CC, SAGE and LL are built at setup from LSS's card legality policy pages (with the card data
  from the official card vault's CSV). The page lists benched heroes in their own table (kept apart in
  `legality.json`), but cards show them as SAGE banned, as the earlier vault snapshot did. A local override
  file (built, `data/legality_overrides.toml`) wins over the result (see `docs/card_data.md`).
* \[ ] Which data does fablazing expose, and on what terms?
* \[x] Does Fabrary's deck data mark which equipment and weapons are in the main deck (the default loadout)?
  The API has main and sideboard counts per card but no separate loadout marker (a main deck may hold two heads).
  The exports merge main and sideboard, so the split is inferred from the PDF's matchups and editable by you;
  an over-full main loadout goes through the default-loadout choice.

## Sources

* [Fabrary – About](https://fabrary.net/about)
* [Silver Age, Compendium Of Rathe To Usher In New Era of Flesh And Blood – StarCityGames](https://articles.starcitygames.com/?p=189903)
* [Silver Age – fabtcg.com](https://fabtcg.com/?p=72212)

