# Player Guide (official)

`guide.html` is the source of the official WaW Zombies Mods player guide. It is a 16:9 PDF book that ships with every release as `WaW_Zombies_v<version>_Guide.pdf`. It replaces the earlier hand-kept guide that lived outside the repo.

The guide is a living document. **Every release that adds, removes or changes something a player would notice updates the guide in the same PR.** See the [release checklist](#release-checklist).

## Build

```sh
python3 scripts/build_guide.py --check     # assets present, versions match (no browser needed)
python3 scripts/build_guide.py             # -> dist/guide/WaW_Zombies_v<version>_Guide.pdf
python3 scripts/build_guide.py --previews dist/guide/previews   # also one PNG per page (needs pdftoppm)
python3 scripts/build_guide.py --art --check
python3 scripts/build_guide.py --art --previews dist/guide/art-previews  # companion Concept_Art.pdf
```

- **Requirements:** Python 3 (standard library only) and a Chromium or Chrome on `PATH`, or set `$CHROMIUM`.
- **Fonts:** the fonts are bundled, so the output is the same on any machine.
- **Page count check:** the build fails if the PDF's page count differs from the number of `<section class="page">` blocks, which usually means a page overflowed.
- **Offline tests:** `tests/test_guide.py` runs with the offline suite. It checks that every referenced image, stylesheet and font exists, and that the guide's version equals `BZ_BUILD_VERSION`.

## Layout

| Path | What |
|---|---|
| `guide.html` | Every page, in order. One `<section class="page …">` per page. |
| `base.css` | Design tokens (palette, type), grain overlay, shared components |
| `pages.css` | Per-page layouts |
| `fonts/` | Bundled web fonts and `fonts.css` (see [Fonts](#fonts)) |
| `img/g/` | In-game screenshots, brightened (see [Images](#images)). The v0.14.0 folder includes captures and frames from the motion checks. |
| [Art book](../art/field.html) | Six paintings and seven model studies. Both books use artwork in [field/](../art/field/). |
| `img/f/` | Concept renders with a faded edge, for full-bleed backgrounds |
| `img/plates/` | Concept art crops from the North Star sheets in `docs/art/`, plus `menus/` captures |
| `img/icons/` | The mod's real HUD icons at 256 px |
| `img/grain.png` | Paper grain tile used on every page |
| `notes/` | Fact sheet, roadmap and screenshot captions gathered for v0.10.0. These are starting points only; check the code before reusing a number. |
| `tools/render_hud_icons.py` | Re-renders `img/icons/` from `scripts/generate_bz_weapon_models.py` |

## Structure of the book

| Pages | Part | Opener headline |
|---|---|---|
| 1–4 | Intro: cover, briefing, contents and glossary, the four modes | |
| 5–16 | I · Enhanced Mode: Stations, Paying at a Station, Room sounds, Classes, Perks, Apex Perks, Pack-a-Punch, Bonus Points, Pack Leader, Elite zombies (two pages) | "Gear up." |
| 17–23 | II · The Arsenal: the six weapons, a page per pair, War Club, melee slot, Mystery Box | "New hardware." |
| 24–27 | III · Squad and Movement: Companions, Squad cues, Movement | "Bring backup." |
| 28–38 | IV · The Zombie Gauntlet: Kino setup, private invites and Steam Online Friends, how a Run works, Directives, Bounties and Requisitions, Boons, what you keep, Roguelite, Perk Machine signs | "One run. New stages." |
| 39–44 | V · The Workshop: art direction, motion, under the hood, timeline, what's cooking | "Built fast. Still cooking." |
| 45 | Back cover: install and get started | |

A small script at the end of `guide.html` fills in the page numbers, so you never edit them by hand:
- every page's folio number (`NN / total`);
- each part opener's page list (`.dv-list`), which counts the pages straight after the opener;
- the Contents page numbers (`.toc .pg`), which point at the part openers in order.

To add a page, add a `<section>` in the right place and, if it belongs to a part, add a matching line to that part's opener list.

## Writing rules

The guide is for players who know WaW zombies but have never seen this mod.
- **Plain language.** Explain a mod term the first time it appears, or use plain words. The Contents page has a short glossary ("Words you'll see"); add new terms there.
- **No console settings** (`bz_enabled`, `fs_game`, …) except on the back-cover install panel, under "Advanced".
- **No dev jargon:** no ADR numbers, issue numbers in feature copy, art-sheet names or pipeline terms. Issue numbers are fine on the What's Cooking page.
- **Distances in rough metres**, taking 1 game unit as about 1 inch, not in game units.
- **The code is the source of truth.** Check numbers (prices, health, round counts, odds) against `mod/` and `scripts/`, not the README or ADRs, which can lag.
- **Label every image:** "In game" for real screenshots, "Concept art" for North Star art. Never pass concept art off as a screenshot.
- **Mark new features** with a `New in X.Y.Z` chip or kicker. Remove the marker once the next minor version ships.
- The guide never claims Activision or Treyarch affiliation. Keep the disclaimer on the back cover.

## Release checklist

Do this in the release PR, before tagging:

1. **Version:** set `<meta name="guide-version">` in `guide.html` and [field.html](../art/field.html) to the new `BZ_BUILD_VERSION`, and update the cover ("Version X · Month YYYY") and the back-cover and art book folios ("· vX"). `tests/test_guide.py` fails until the versions match.
2. **Feature pages:** update every page whose facts changed (prices, perks, weapons, modes, maps). Add pages for new features, and remove anything retired.
3. **Glossary:** add any new term to the Contents page.
4. **Timeline** (Part V, "Twenty-eight days"): add the release to the `items` list in the timeline script, and update the headline, the lede, the Part V opener and Contents wording, the day and playtest counts, and `DAYS` (the scale) if the span grew. Labels alternate above and below the line; check the last few do not touch.
5. **What's Cooking:** move shipped items out, and refresh in-progress and next items from the issue tracker. The intro line names the current version and what it brings; keep it free of a ship date until the release is published.
6. **Briefing stats** (page 2): recount perks, weapons, Companions and so on.
7. **Build and review:** run `python3 scripts/build_guide.py --previews dist/guide/previews` and look at every changed page for overflow, clipped text, or a HUD fragment showing in a crop.
8. **Ship:** attach `dist/guide/WaW_Zombies_v<version>_Guide.pdf` to the GitHub release with the mod files and `SHA256SUMS.txt`.

## Images

- **In-game screenshots** in `img/g/` are JPEGs from the mod's own test runs and earlier release guides, named `<build>-<nnn>.jpg` or `<build>/<capture>.jpg`. Most are 1280×720. For video stills the number after the hyphen is the zero-based frame at 30 fps. See [capture notes](notes/screenshots.md). Before adding a capture, brighten it the same way (CSS brightness 1.22, contrast 1.07, saturation 1.05, JPEG quality 90):

  ```sh
  magick in.png -evaluate multiply 1.22 -function polynomial 1.07,-0.035 -modulate 100,105 -quality 90 img/g/<build>-<nnn>.jpg
  ```

  Crop out debug text and the build string. Don't use captures that show retired content.
- **Concept art** includes the North Star sheets, paintings, transparent cutouts and assembled model renders. Frame each view with CSS. See [the art book notes](../art/README.md#field-paintings-and-model-studies) for the source of each type of study.
- **HUD icons:** after adding or changing a HUD icon in the mod, run `python3 docs/guide/tools/render_hud_icons.py`.

## Fonts

All bundled fonts are from Google Fonts (latin subset, under `fonts/`):
- **SIL Open Font License 1.1:** Barlow, Barlow Condensed, Big Shoulders Display, Big Shoulders Stencil Display, IBM Plex Mono, IBM Plex Sans Condensed, Newsreader.
- **Apache License 2.0:** Special Elite.

The latin subset covers basic Latin, accents and common punctuation (`×`, `·`, `–`, `’`) but not symbols such as `→`, which would fall back to whatever system font the building machine has. Write words instead ("100 to 160", not "100 → 160").
