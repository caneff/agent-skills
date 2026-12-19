# Edit a live page

Change the HTML of a puzzle that is already on LMD (#1720), where Chris once pasted it
into LMD's edit form by hand. Inputs: the LMD puzzle id, the new page HTML (a file, with
the image id already in it, no `{{IMAGE_ID}}`, not empty), the page's slug and SudokuPad
link as the archive wants them, and optionally a values file holding only the keys that
change (the driver's header lists the keys and their rules). The failure rule of
`../SKILL.md` applies: a failing step stops the run, and a driver failure after "Change"
was clicked means the page may have changed, so say so.

1. Run the stream gate and the stream browser endpoint check, as Output steps 3 and 4 of
   `../SKILL.md`.
2. Run the driver in edit mode through Windows `node.exe`; it opens
   `Raetselportal/Eigene/einstellen.php?id=<id>`, replaces the English page HTML, clicks
   "Change", and checks LMD's "The puzzle has been changed." notice for that id:

   ```
   mkdir -p ~/lmd-pages/work/<slug>/edit && cd ~/lmd-pages/work/<slug>/edit && node.exe "$(wslpath -w ~/.agents/skills/create-lmd-page/lmd_driver.mjs)" --endpoint http://127.0.0.1:9334 --edit <id> --template "$(wslpath -w page.html)" > edit.json
   ```

   Work in the `edit/` subfolder, so a create run's `page.html` (still holding
   `{{IMAGE_ID}}`) and `values.json` (holding `slug` and `sudoku`) are never reused: the
   driver refuses both in edit mode. Write the edited page as `edit/page.html`. Add
   `--values "$(wslpath -w edit-values.json)"` to the command: every edit needs a
   revision comment, which LMD shows solvers, so put `"comment": "<what changed>"` in
   `edit-values.json` (and any fields that change too). LMD saves nothing without one, so
   the driver refuses an edit with no comment before it opens a browser (#1890, #2635).
   The edit form of a puzzle not yet activated has no comment field, so there the comment
   is left out, solvers see none and the driver prints `"comment_posted": false`: say so;
   give one all the same (#2982). When the board changes, render the new image as Output
   step 2 of `../SKILL.md` does (into `edit/board.png`), put `{{IMAGE_ID}}` in
   `edit/page.html` where the old id was, add `"slug": "<slug>"` to `edit-values.json`,
   and add `--png "$(wslpath -w board.png)"`: the driver uploads it under that slug and
   fills the placeholder (#1847). After a failure past the upload, rerun with `--image-id
   <id>` in place of `--png`, as the retry in Output step 6 of `../SKILL.md` does, never a
   second upload. It leaves every other field, the activation choice and its date fields
   included, as the form served it, and it never clicks "Aktivieren": activation is
   Chris's alone. A non-zero exit is a failure.
3. Re-archive with `../SKILL.md` § Archive's command, the same `<slug>` and
   `<sudokupad-link>` and `--lmd <id>` set to this puzzle's id; the archive's folder is
   named by that id, and re-archiving replaces it. Like `../SKILL.md` § Archive, it reads
   the page logged out, so it runs only for a puzzle that is active: when Chris has not
   activated it yet, say the archive waits for his "Aktivieren" and stop there. A failed
   archive does not undo the edit: say that too.
