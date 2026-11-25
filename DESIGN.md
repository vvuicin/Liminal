# Liminal interface

Visual source: `design/Liminal.fig`, exported 25 November 2026, Design System page and System Page frame 163:1248. The source includes reusable search, residency, effect thumbnail, timeline, progress and setup components. `frontend/src/design-system.css` implements the shared theme over the functional component styles.

The application uses JetBrains Mono, charcoal page surfaces (#1a1a1a), near-black panels (#0a0a0a), raised charcoal cards, subdued steel headings and warm yellow (#c7c11d) actions. Panels have 20px radii, cards 10px, search controls 27px. Resident badges use green; Potential Resident badges use blue; past labels use yellow. Labels always carry meaning independently of their color.

The Systems overview places system identity and reference facts beside the weekly activity timeline. Below it, current and past residency occupy adjacent desktop columns and the public feeds occupy the third column. Possible past residents remain separate. Narrow displays stack the composition. Corporation and character reports reuse the same typography, cards, panels, controls, progress and modal patterns with their existing report content and navigation.

Residency cards retain a fixed 128px height and scroll after two and a half visible cards per column. Padding belongs to the scroll container and is accounted for separately. Top pilot/ship cards preserve their existing content height. Public facts and uncertainty must remain visible; the design does not introduce inferred exits, eviction claims or fabricated metadata.

The System profile follows the source's 52px identity row (name and class/effect/static summary on the left, effect thumbnail on the right), 16px gaps around its divider, and two metadata columns with vertical rules. Connections use paired code/destination labels; region and constellation use neutral labels. Effect modifiers use 8px/12px type and the effect color. The profile is at least 205px high and can grow when real connection lists wrap. Its section heading sits outside the panel, aligned with the timeline heading.

Effect thumbnails are the original embedded images extracted from the Figma export, under `frontend/public/effects`. VANILLA has no effect image. The existing Liminal logo and crosshair assets are reused. The exact-coordinate solar map and sun-centered D-scan coverage remain accessible under the expandable “Solar system & D-scan” control below the results, so it does not alter the compact profile layout. Wandering types are possible reference connections, never observed exits.
