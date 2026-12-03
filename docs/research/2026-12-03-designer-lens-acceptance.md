# The designer lens's first two runs (#2230)

2026-12-03. `/polish-audit designer` was run on two repos at the commits the
ticket names, each by one Opus agent that had not read the issues the runs are
judged against. Each checkout's history stopped at its commit, and the agents
were told to open nothing on GitHub and nothing of ours outside it. They read a
copy of the briefs with `lens-rules.md` rule 11's worked case cut out, because
that example names the buried settings.

The briefs they read were those of commit 381c636f. `lens-designer.md`,
`live-layer.md`, `lens-rules.md` and `polish.py` changed after the runs, mostly
to fill gaps the runs reported, so the table is a result for that version and
not for the text as merged.

| Repo | Commit | Expected | Found |
| --- | --- | --- | --- |
| sudokupad-scripts | dbb0115c | the missing pen button | yes, round 1, finding 1 |
| sudokupad-scripts | dbb0115c | the buried settings | yes, round 1, finding 4 |
| penpa-edit | 687ab5aa | the old setter page while the solve page loads | yes, round 1, finding 2 |
| penpa-edit | 687ab5aa | the broken link that leaves the user on that page | yes, round 1, finding 3 |

Nothing expected was missed. Both runs used all three rounds and were still
finding new things in the third, so they stopped on the cap and not because they
ran dry. Each run took about 345,000 tokens, and 13 (penpa-edit) and 19
(sudokupad-scripts) minutes.

The findings below are the agents' opinions. Only the four in the table were
checked by anyone else, and that check was a read of the row (and of the picture
for the penpa-edit loading page). Open issues were not read, so some may be filed
already.

A `Ruling:` line names the ruling or recorded decision a finding conflicts with,
as the run wrote it.

## sudokupad-scripts

### sudokupad-scripts, round 1

1. Pen Tool Extras installs and the page looks exactly as it did before.
   Change: Remove the step: on its first run Pen Tool Extras turns SudokuPad's Enable Pen Tool on, once, and then leaves that switch to the user. Delete the "turn it on first" sentence from the homepage. UI Tweaks and Auto Rules Resizer can stay silent: they change what is there.
2. Color by Digit records its own opening coloring as the player's moves.
   Change: The first coloring of a puzzle should not be a move. Draw the colors of givens as the script's own layer, as it already does for digit shades, so there is nothing to undo or save; at the least, take the opening batch out of the history and the saved progress.
3. Opening a script's settings clicks the board underneath, and the next digit typed overwrites the solver's digits.
   Change: Swallow the rest of the press that opened the dialog: the settings dialog must not close before the click has finished, so the board never sees any part of it. The fix goes in the shared settings-entry code and reaches every script.
4. Every script's settings sit at the bottom of SudokuPad's settings, in a closed Experimental group, mixed with SudokuPad's own entries.
   Change: Give the scripts one group of their own, named ChinStrap's scripts, open, and first in the list, with one row each. Then the footnote sentence is not needed. If SudokuPad takes no new group, one entry that opens one dialog with a tab per script does the same.
5. Installed on its own, Text Anywhere writes in pale pink on white.
   Change: Give Text Anywhere its own nine colors, the same on every install, and start on the dark gray. Copying SudokuPad's pen colors is the cause: those are made for thick lines, not small text.
6. The click that should start the second note only closes the first, and the digits typed next change the color.
   Change: One click closes the open note and starts the next where it landed, while the Text Anywhere tool is selected. Esc, or a click off the board and its margin, is how you finish with no new note.
7. A right click deletes a note at once and nothing brings it back.
   Change: Show a small "Note deleted. Undo" bar for a few seconds after any delete, with its own Undo, held by Text Anywhere and not in SudokuPad's history. With that, the trash button no longer has to ask either.
   Ruling: docs/adr/0004-text-anywhere-notes-stay-off-the-undo-stack.md, 2026-11-10
8. No dialog or panel leads to help; what each dialog offers instead is "Copy error log" and "Clear".
   Change: Put a Help link in the title row of every dialog, to that script's page on the website (a section of the homepage where it has none). Show the error-log row only when there is something in the log. The panel can stay wordless once help is one click away.
9. On a fresh page the row and column numbers are the loudest thing on the screen.
   Change: Start with the top and left only, in regular weight, smaller (about 60%) and gray, with no band. The numbers get their weight when a cell is selected, which the highlight already does. Everything louder stays a choice.
10. Of two buttons side by side, one shows what is on and the other shows what comes next.
   Change: Replace the paging button with a three-part switch, solid, dashed and arrow, with the current one lit. One press reaches any style and nothing has to be read as a forecast.

### sudokupad-scripts, round 2

1. With Dark Page on, a note beside the board is dark gray on black.
   Change: A note off the board picks its shade from what is behind it: keep the hue and lighten it until it is readable on a dark page. The user chooses a color, not a color for each background.
2. Dark Page stops at the menus and dialogs: they open as bright white sheets on a black page.
   Change: Darken the scripts' own two menus and seven dialogs first, from one set of shared colors, then SudokuPad's dialogs. Color samples inside them keep a white cell behind them, since they stand for the board.
3. The instruction for picking a cell is purple text-bar on SudokuPad's purple bar, far from the board.
   Change: Show the choice on the board: the cell under the pointer fills, the numbers renumber live as you move, and Pick range shades the rectangle from the first cell. Then one short line touching the board, in a light color, is enough.
4. The button carries a word, three colored chips with digits, and an arrow, and none of them can be read at normal size.
   Change: One symbol, lit when on like the Grid Labels button beside it: a cell split into two colors. The word and the chips go; the board already shows the colors, and the menu names the profile. Make the whole lower right corner the arrow's target.
5. You can add one profile of your own, then you are told to delete one.
   Change: Drop the limit and let the list scroll. If the menu must stay short, show the first six there. The counter and the message go with the limit.
6. When a part is switched off because SudokuPad changed, its button still looks switched on.
   Change: Gray out the button of a part that is off, with the reason in its tooltip. In the bar, make "Check for an update" the first action and Report the second.
7. Two pixel limits for the automatic size are the whole settings dialog, and a refused value is explained in the opposite corner.
   Change: Remove both boxes. The user already shows the size they want by dragging a corner; offer "Use this size for every puzzle" for the size on screen. With no number to type there is nothing to refuse or explain.
8. Dark Page's dialog shows the one color three times.
   Change: Keep one: a row of six good dark colors to click, plus a Custom swatch, with the page itself as the preview. Remove the block with the white square.
9. Every row jumps as its picture arrives, and one busy answer leaves the rest saying Loading.
   Change: Reserve the picture's box from the start, in pale gray, and draw into it, so nothing moves and the word Loading is not needed. While the script waits out a busy site, say so once at the top of the list: "The site is busy; pictures continue in 30 s".
10. In a short window Text Anywhere's dialog fills the screen and its Save button is below the edge.
   Change: Keep the button row in view while the rest scrolls. Better, make the dialog shorter: Size and Opacity are in the panel already, so the two rows and their two "Slider in panel" boxes can go.

### sudokupad-scripts, round 3

1. The homepage pictures show an empty grid, a slide called "Start" and screenshots too small to read.
   Change: Lead every script with its result at full frame: a board with colored, dashed and arrow lines; a board colored odd and even; Dark Page before and after, split down the middle. Keep the step-by-step slides on the details page.
2. Unticking the last of Cell and Digit does nothing and says nothing.
   Change: Replace the two boxes by one three-way choice, Cells, Digits or Both, which cannot be empty. On and off stays with the button.
3. In Both, a digit is drawn in a shade of its own cell's color.
   Change: When a cell is colored, draw its digit in the normal ink. Color the digit only where the cell is not colored. Then Both means "cells where possible, otherwise the marks", and nothing is said twice.
4. The label dialog asks nine questions about how the numbers look, and some of its answers are not true.
   Change: Offer three looks to click, each drawn as a small sample: Quiet, Banded and Match page, with Size and Color beside them. Drop band color, highlight color, bold and the Dark Page frame as separate questions. If highlight color stays, its swatch shows the color that is drawn.
5. Zoom into a large puzzle and the labels slide out of sight.
   Change: Pin the numbers to the edges of the view while zoomed, as a spreadsheet pins its headers, and show only the top and the left then.
6. UI Tweaks explains at length options that will do nothing for the person reading.
   Change: Show an option only when what it depends on is on. Make Tab and Right-drag plain behavior and drop both as settings. Wrap whenever the row is too long and drop that setting too. What is left is three short rows: digit pad size first, then Hide Select and Mouse wheel, with no paragraphs.
7. The rules pane's font buttons are 24 by 16 px, say "f+" and "f-", and exist only under the pointer.
   Change: Use the form everyone knows, a small A and a large A, at least 24 px high, faintly visible at all times in the pane's top right corner. Gray out the one that has reached its end. Give the corners a visible grip.
8. Moving to another browser means copying seven dialogs one at a time, and a mistake is answered with "not JSON".
   Change: One Copy and one Paste for all the installed scripts, in the group proposed in round 1. Pasting says what it brought: "Settings for 5 scripts applied." A bad paste says "That is not a copy of these settings. Copy them again in the other browser."
9. The details pages answer "how do I use it" with paragraphs in a narrow column.
   Change: One sentence a card and a small picture where a sentence is not enough. What is longer belongs in the full reference, which the page links already. Several of these paragraphs go away with the settings they describe.

## penpa-edit

### penpa-edit, round 1

1. The homepage is Penpa+'s setter editor, with nothing that names or leads to the solve page.
   Change: Make the bare address the solver's door: the existing paste-a-link page, with a sample puzzle to try and one link 'Make a puzzle' to the editor. Links with data keep going where they go now. Start the README with what the solve page is and one picture.
2. While the solve page loads, a different product shows: Penpa+'s light setter page.
   Change: Never paint the old page. Hide Penpa+'s markup from the first byte with a style in the head, set the saved theme there too, and show the empty desk frame (top bar and card outlines) until the scripts are ready, with a plain message if they fail.
3. A damaged link ends on a decoder error and then the setter's editor.
   Change: Drop the dialog. Show the paste page with the bad link in the box and one line: 'This link is incomplete. Copy the whole link and paste it here.' It already exists and is the right place to be left. The raw decoder error goes to the console.
4. The welcome is a list of differences from Penpa+, over a puzzle whose clock is already running.
   Change: Remove the dialog. The Mouse card already teaches the current tool; teach each other feature where it is met (the empty Pinned card, Try's tooltip). Keep 'What differs from Penpa+' as an entry in Help. If the dialog stays, the clock must wait for it.
   Ruling: Chris, 2026-11-23: the welcome says only what differs from Penpa+'s page (docs/ui/welcome.js); marked seen as it starts, replayable from Settings.
5. The columns are the wrong way round: the rules are squeezed into 260 px while 410 px on the right is mostly empty.
   Change: Give the left column the width the right one has, when there are rules, and shrink the right to what two chips need. Ask first whether Pinned, Mode and Recent need to be three cards: one Tools card (chips, then the current tool's styles) would fit 300 px and remove two title bars.
   Ruling: Chris, 2026-11-13: pinned, mode and recent all on the right, mouse and rules on the left; Recent its own window. The widths are not ruled; merging the cards is.
6. The current tool is announced five times at once.
   Change: Keep two: the lit chip in Pinned and the Board header's chip beside the work. Thin the frame to one pixel of the pin colour, and let the Mouse card start with its gestures. The Mode field becomes 'Find a tool...', since the name is beside it.
   Ruling: Chris, 2026-11-13: 'even more clear visually what mode we are in', then all four cues; 2026-11-16: the mode label in the board bar way bigger.
7. On a Slitherlink, clicking an edge does nothing.
   Change: Make a left click on an edge toggle that edge, as a drag of length one. The gesture is free in this tool, so no row of help is needed beyond 'Click or drag: line'. Explaining the dead click instead would leave it dead.
8. Try puts Discard under the pointer, and nothing on the board shows what belongs to the trial.
   Change: Take the trial out of the toolbar: while one is on, show a strip on the Board card, 'Trial - Keep / Discard', so nothing else moves, and draw trial entries lighter until kept. Drop Keep all and Discard all; pressing twice does the same.
9. Theme, the setting people open Settings for, is below the fold, and there is no Help anywhere on the page.
   Change: Put Theme first, with a System choice so most people never need it. Put 'Any colour matches a green line', 'Surface second colour', 'Save a copy to the browser history' and 'Ask before leaving' under Advanced, or ask whether a solver needs them. Add a '?' button to the top bar holding shortcuts, what differs from Penpa+, and contact.
10. Solving the puzzle earns a small grey dialog that does not say the time.
   Change: Do not cover the board with a dialog. Let the finished grid stay lit, turn the frame green, and put one line on the Board card: 'Solved in 12:41', with the setter's own message if there is one.

### penpa-edit, round 2

1. The picker calls a tool one thing and the rest of the page calls it another.
   Change: One name per tool everywhere, the plain one: Digits, Corner marks, Shade, Thermometer. Penpa+'s names stay as words the search matches and as the tooltip, not as text on the page.
   Ruling: The repo's decisions of 2026-11-17 (#287, the picker and chips use Penpa+'s names) and 2026-11-18 (#336, the picker puts the plain name first). Chris, 2026-11-13: tools are named by what they do.
2. Dark mode keeps a 690 px white square in the middle.
   Change: First step: paint only the grid and its clues, not the margin, and soften the white to about 90% in dark. Then decide on a true dark board, with ink inverted and the setter's own colours kept.
   Ruling: AGENTS.md, 2026-11-30: the canvas stays white in dark. Chris, 2026-11-13, had asked for dark with the board in Penpa+'s own dark theme.
3. At 2560x1440 the controls shrink beside the content, pin names are cut and the Mode card gets a scroll bar.
   Change: Scale the whole page by one factor, chrome included, and stop scaling earlier. Size the right column to its longest chip, and let a card with free desk under it grow instead of scroll.
4. Reset layout does not bring closed cards back, and slides the board to the left edge.
   Change: Reset layout means as on the first visit: every card open, default places. A solver who wants cards closed can close them again. With cards closed, centre the board.
   Ruling: GLOSSARY.md, 2026-11-18 (#340): a closed card stays closed through a reload and Reset layout.
5. Widening or moving a card covers the card beside it.
   Change: Ask whether free placement earns its cost. Columns with draggable dividers, and cards that snap into a column's order, would make an overlap impossible and leave nothing for the overlap nudging to repair. If free placement stays, the board gives way as a card is widened.
   Ruling: Chris, 2026-11-13: 'I like the desk setup', the desk's cards can be rearranged; 'windows should be resizeable'.
6. The Penpa+ button throws a dark-theme solver onto a white, unrelated page.
   Change: Ask whether a solver needs this in the main bar. It is an escape hatch: move it under Help as 'Open in classic Penpa+', carry the theme over, and call the way back 'Back to ChinStrap'.
   Ruling: Chris, 2026-11-23: the welcome names the Penpa+ button and 'Back to new UI'. .out-of-scope (2026-11-22) keeps the button as an escape hatch; it does not rule its place or words.
7. Holding Shift for one corner mark repaints the page, and its 'held' badge is cut to 'H...'.
   Change: Treat a hold as part of the Digits tool: keep the frame, pin and help as they are and change only the Board header's chip to 'Corner marks'. The badge can then go.
8. A cross-hair icon beside Fit, called 'Change size', adds rows and columns to the puzzle.
   Change: Move it out of the zoom group: almost no solve needs scratch rows. Put it in a menu as 'Add blank rows or columns...', and put the buttons on the board's own edges, where their meaning is plain. Keep only - + Fit in the header.
9. The Mouse card lists gestures that do not work on the board in front of you.
   Change: Show only the rows that work on this grid and drop the note everywhere. Show the three or four main gestures and fold the rest under 'More'.
   Ruling: Chris, 2026-11-16: the Mouse card's wording is accepted for now, to be revisited.
10. With no puzzle, the page asks for one kind of link, shows its address twice and refuses the other common kind.
   Change: Accept what the engine can import, so the refusal is seldom needed. Drop the example addresses: 'Paste a puzzle link from Penpa+ or puzz.link', one box that opens on paste with no Open button, and a sample puzzle below.

### penpa-edit, round 3

1. A long puzzle title prints straight over the toolbar.
   Change: Give the title its own place: at the top of the Rules card, wrapping, with the author under it, which belongs with the rules and leaves the bar to the controls. At the least, cut it with an ellipsis before the first button.
   Ruling: Chris, 2026-11-16: title and author bigger and front and centre. Only the move conflicts; the ellipsis does not.
2. Searching 'cage' and pressing Enter gives a thermometer.
   Change: While searching, show a flat list, best match first: the tool's name, then its other names, then its group. No headings to arrow through, one highlight, Enter always picks it.
3. A finished but wrong answer is met with silence, and the page never says whether it can check.
   Change: Say by the clock whether this puzzle is checked as you go ('Checks itself', or 'No answer included'). That needs no button and gives nothing away. Telling a full but wrong grid apart is a second step, for grids that can be full.
   Ruling: Chris, 2026-11-14: the Check button is removed, since Penpa+ compares the board at every change; a mistake check is a possible later feature. A label does not bring the button back.
4. Adding a row to a sudoku silently switches off conflict marking, and Undo does not take the row back.
   Change: Mend the check for a sudoku with a margin. Until then do not offer the size change on one, and make the change an undo step like any other.
5. A tool can be called 'Fat Black'.
   Change: Make colour and weight styles of one tool, Arrow, picked from its Style row, and show every symbol tool by its picture. The internal names leave the list. That also shrinks the 108-tool group.
   Ruling: Chris, 2026-11-16: a symbol in sizes or colours is one entry with them under it (docs/ui/tool-guide.js). This goes one step further.
6. Board coordinates draw a solid black frame in dark and stand away from the grid.
   Change: Put small grey numbers right against the grid's edge, on the margin that is already blank, with no band. Two sides are enough by default.
   Ruling: GLOSSARY.md: the labels sit in a gutter outside the board, never on it; all four sides on by default (#509).
7. The Cards menu ticks Recent when there is no Recent card to be seen.
   Change: Remove the question: make Recent a row at the bottom of the Pinned card that appears once there is something in it. If it stays a card, grey it out while empty, as Rules already is.
   Ruling: Chris, 2026-11-13: 'Recent tools should be its own window'. Greying it out does not conflict.
8. Dialogs, the welcome and Settings look like the component library, not like the page.
   Change: Set Web Awesome's brand colour, surface, radius and text sizes from the desk's own values once, so every dialog, switch and link follows. Make the three slabs plain links or quiet buttons.
