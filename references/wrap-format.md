# wrap.md

`$WORKDIR/wrap.md` is the deck. `wrapped.py wrap` writes it with the default slides; you write the
copy into it; `render` and `export` build the site and carousel from it. It's your working file: the
user reviews the deck as a table in chat (`render --table`) and tells you what to change. (Someone
running the scripts without an agent edits it by hand.)

```markdown
# Ada's 2026, Wrapped

## commits
number: 819
title: commits this year
line: 394,312 lines added, 71,344 deleted, across 13 repos.
joke: 140 of them say 'fix'. Honesty is a feature.

## repos
title: Your top projects
- acme-mobile: 358 commits
- Orbit: 258 commits
joke: 465 commits for public radio. 96 nobody asked for.

## hours
big: 12 PM
title: is when you ship most
line: Tuesdays were the power day. 36 commits after dark.
joke: Lunch is more of a suggestion.
```

## Rules

- **One section per slide**, `## <id>`. The order of the sections is the order of the slides.
  Delete a section to drop that slide.
- **The file is the deck.** A text key left out means no text there: leave out `joke:` and the
  slide has no joke.
- **What each kind of slide shows** (a key it doesn't show is reported, not used):

  | Kind | Slides | Shows |
  |---|---|---|
  | intro, outro | `intro`, `outro` | title, line |
  | number | `commits`, `unpushed`, `biggest`, `agents`, `copilot`, `x-<name>` | number, title, line, joke |
  | calendar | `streak` | number, title, line, joke |
  | clock | `hours` | big, title, line, joke |
  | list | `repos`, `x-<name>-<ranking>` | title, rows, joke |
  | grid | `shipping`, `ai`, `x-<name>-stats` | title, rows, joke |
  | bars | `languages` | title, joke (the bars come from the data) |
  | persona | `persona` | kicker, title, rows, line |

- **`number:`** is the big number (`3021`, `3,021`, or `65+` for a capped count). **`big:`** is the
  clock's text. **`- label: value`** lines are a list or grid's rows. They start as the data. Change
  one when a different figure tells the story better (agent hours rather than prompts); `render` lists
  every number and row that differs from the data, so nothing changes silently.
- **`&nbsp;`** joins two words so the last row doesn't end on one lone word.
- **`&wj;`** right after a hyphen keeps the word from breaking there (`dev-&wj;wrapped`). `render
  --check` flags a word broken at its hyphen. **`&wbr;`** marks where a long link may break instead
  (`github.com/randyramig/&wbr;dev-&wj;wrapped`), so it doesn't run off the slide.
- **Off by default:** `x-<name>-stats` (a source's extra highlights). Add a section with that id to
  turn it on. `render` lists the ones that are off.
- **A new slide:** a section with a new id and `kind: number`, `grid` or `list`, plus its number or
  rows and text. It goes where the section is.
- Data-only parts (the calendar, the clock's hours, the language bars) aren't in the file.

## Commands

- `wrap`: write `wrap.md` from the defaults. Refuses if it exists.
- `wrap --refresh`: after the data changed (Back to Intake, a new source, a fix). A number or rows
  still equal to the old data take the new data; one someone changed stays, with a note. A text line
  still equal to the default follows the data; any other line is kept as written, and one quoting a
  number the data no longer has is listed, for you to rewrite. New slides get their default text and
  a note; slides whose data is gone are removed.
- `wrap --fresh`: start over from the defaults (the text is lost).
- `render [--check]`: print the deck, list what it couldn't use and what differs from the data, build
  `site/index.html`; `--check` measures the text as laid out.

A v0.1 wrap's `data/copy.json` is still read when there's no `wrap.md`, and `wrap` starts `wrap.md`
from it.
