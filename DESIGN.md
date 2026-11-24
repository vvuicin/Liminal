# Liminal interface

Visual source: `design/Liminal.fig`, exported 25 November 2026, Design System page and System Page frame 163:1248. The source includes reusable search, residency, effect thumbnail, timeline, progress and setup components. `frontend/src/design-system.css` implements the shared theme over the functional component styles.

The application uses JetBrains Mono, charcoal page surfaces (#1a1a1a), near-black panels (#0a0a0a), raised charcoal cards, subdued steel headings and warm yellow (#c7c11d) actions. Panels have 20px radii, cards 10px, search controls 27px. Resident badges use green; Potential Resident badges use blue; past labels use yellow. Labels always carry meaning independently of their color.

The Systems overview places system identity and reference facts beside the weekly activity timeline. Below it, current and past residency occupy adjacent desktop columns and the public feeds occupy the third column. Possible past residents remain separate. Narrow displays stack the composition. Corporation and character reports reuse the same typography, cards, panels, controls, progress and modal patterns with their existing report content and navigation.

Residency cards retain a fixed 128px height and scroll after two and a half visible cards per column. Padding belongs to the scroll container and is accounted for separately. Top pilot/ship cards preserve their existing content height. Public facts and uncertainty must remain visible; the design does not introduce inferred exits, eviction claims or fabricated metadata.

Effect thumbnails are the original embedded images extracted from the Figma export, under `frontend/public/effects`. VANILLA has no effect image. The existing Liminal logo and crosshair assets are reused. The exact-coordinate solar map and sun-centered D-scan coverage remain accessible under the system overview's expandable “Solar system & D-scan” control.
