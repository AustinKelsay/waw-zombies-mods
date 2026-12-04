# WaW Zombies menu capture rubric

Score the candidate from anonymized, unedited client captures against the five [North Star reference screens](MENU_NORTHSTAR.md). The total is **50 points**. Give each category one integer from 0 to 10 for the capture set. Use the anchors below and interpolate for mixed performance. A 0 means the category fails throughout or the required content is absent. Record one visible example for each score, with the screen and state.

## Capture set

- Capture all four stations and Co-op Server Setup at 1280x720 and 1920x1080 with the whole client area visible. Keep the map, scene brightness, display settings and state as consistent between candidates as possible. Show a dark and a bright station background somewhere in the set.
- Match the important conditions in the references. Exact points and weapon names can vary when they keep the same state combinations. Include an owned Standard perk, a ready Tier II, a locked Tier II, an unaffordable action, an active class and a focused swap. For Arsenal include equipped melee, a refill, one missing prerequisite and a named Companion upgrade alongside a full or empty slot. At the press show a held primary and the locked second step. Add an upgraded or ineligible weapon capture to demonstrate the corresponding states.
- Capture a fresh Gauntlet selection and a queued continuation in setup or the lobby. Include a Classic or Enhanced map picker view. Add one hover/focus frame and one purchase or denial feedback frame if these states are absent from the primary captures.
- Mark missing evidence and identify the state that needs another capture. Shots with a debug overlay or geometry hidden by an unrelated popup should be replaced. Keep the original screenshot size for readability scoring. For geometric comparison use the centered 4:3 area, normalized to 640x480, for stations. Use the visible foreground frame in the co-op screen.
- Score consistency across the set. A candidate with one materially deficient screen cannot receive 10 in the affected category. Judge equivalent WaW-native materials and fonts by their visible effect. Match of the photograph, map lighting or mockup font pixels is outside the score.

## 1. Theme fit with World at War · 10 points

Inspect the title strip, row/board treatment, typography and use of color. Look for recognizable station identity within the same family.

| Points | Anchor |
| ---: | --- |
| 2 | Bright cyan/navy surfaces, modern cards or badges dominate. Only the names or scenery place the panels in WaW. |
| 5 | A largely dark and muted palette, with some native cues. Generic framing or inconsistent accent use weakens the resemblance across multiple screens. |
| 8 | Warm metal, restrained enamel, flat rules and stock-like title and focus give consistent WaW character. Identity survives across stations with one or two minor misses. |
| 10 | Station plates, the mode comparison and lobby treatment read as one WaW family. Whitewash text and warm stock focus lead the eye, shipped marks anchor identity, and decoration stays subordinate to the information. |

## 2. Structure and scanability · 10 points

Look for the shortest route from reading the header to identifying the action and its consequence.

| Points | Anchor |
| ---: | --- |
| 2 | Categories are mixed, repeated prices compete with choices, or essential purchase context is missing. |
| 5 | Most groups have signposts. Several repeated costs, disconnected upgrades or buried class, weapon or squad context still slow scanning. |
| 8 | Base and Tier II pair directly, class effects are easy to compare, Arsenal trays and owner slots are distinct, and PaP shows the held weapon. One minor group or redundant line remains. |
| 10 | Every action is discoverable where expected. Each shows a useful effect and a single action/state field. Weapon, class, shared squad capacity and fresh/queued mode context sit next to the decisions they govern. |

## 3. Layout and alignment · 10 points

Check geometry independently of whether copy is correct. Useful reference measurements are the content edges, repeated baselines, status lanes and safe margin.

| Points | Anchor |
| ---: | --- |
| 2 | Essential content overlaps, falls outside the safe area, or distorts across aspect ratios. |
| 5 | The screens are usable, but gutters, baselines, price columns or footer alignment visibly wander. A dense screen crowds either help or choices. |
| 8 | Rows, columns and footer follow a clear fixed grid with consistent insets. The wide fills and the compact press both sit in safe space. A few deviations or cramped spots remain. |
| 10 | All five compositions align on their intended grid, with balanced spacing and repeatable action lanes. Focus and feedback changes keep the frame stable. The 4:3 station composition is proportionate and centered at both capture sizes. |

## 4. State clarity · 10 points

Use the known setup state to compare what the screen promises with the action that is currently available. Check differences using text and shape as well as color.

| Points | Anchor |
| ---: | --- |
| 2 | The player cannot tell ready from owned, equipped or blocked. Locks lack reasons or suggest incorrect actions. |
| 5 | Labels reveal most states. Focus routinely makes blocked items appear purchasable, or several special states depend on guessing from color or feedback after a click. |
| 8 | Focus, readiness, ownership, funds and prerequisite states are distinct. The screen explains most blockers at the row. A rare companion, refill or continuation state is ambiguous. |
| 10 | Ready, focused, short, locked, owned, equipped and maxed are consistently distinguishable. Each lock gives its real reason. Ammo, free equip and per-Companion upgrades identify the operation. The selected mode survives focus changes and fresh and queued actions are explicit. Feedback confirms the actual outcome. |

## 5. Readability · 10 points

Read the screenshots at their native size. Check labels and secondary lines against the darkest and brightest available scenes. Readability measures whether the text can be read comfortably. Placement errors belong to Layout and Alignment.

| Points | Anchor |
| ---: | --- |
| 2 | Key text requires zoom at 720p, disappears against the world, or uses illegible tiny labels. |
| 5 | Titles and most actions are legible. Several secondary lines, lock reasons, points numbers or feedback require extra effort at 720p. |
| 8 | Names, prices, effects, feedback and reasons are clear at 720p and 1080p. At most a few secondary strings are tight or overly abbreviated. |
| 10 | All actionable and supporting text is easily readable at 720p and 1080p, including the smallest secondary lane. It meets the North Star's ink-height floors and works over both bright and dark scenery. Plain language and short lines keep the reader moving. |

Report category scores in order, then the total out of 50. Record gameplay or automation regressions separately as acceptance blockers. Verify purchase routing, selector compatibility, save behavior and guest parity with the existing gameplay gates.
