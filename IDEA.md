Liminal is a wormhole-intelligence web application for EVE Online. It uses public J-space killmail history to produce useful, explainable estimates of who likely lives in a wormhole system and where a character likely calls home.

The core idea is that a corporation's sustained local activity across rotating wormhole connections is a much stronger signal of residency than isolated kill counts. The tool looks for repeated activity across distinct weeks, local home-utility losses (rolling ships, haulers, scanners, pods, ratting ships), recurring pilots, and system concentration relative to other wormholes (so large roaming hunter groups are distinguished from true local residents), while handling special systems correctly: Thera can have permanent residents because of its NPC stations despite being non-anchorable, whereas shattered wormholes cannot. It then presents a confidence-labelled inference rather than claiming certainty.

The product has three complementary views:

- **System:** enter a J-system to see likely current residents, historical residents, visiting/roaming groups, supporting evidence, and meaningful occupancy changes.
- **Character:** enter a character to see probable home-system candidates, direct combat evidence, corporation-inferred evidence, mobility, and whether the character appears resident, resident with roaming, nomadic, or unknown.
- **Follow:** connect an EVE character through SSO and receive the existing System intelligence report automatically when that authorized character enters a new wormhole. The location remains strictly isolated and private, and is never added to public intelligence data.

An important differentiator is **eviction-aware intelligence**. If a public wormhole killmail shows that a corporation lost a qualifying player-owned structure (weighting Citadels and Engineering Complexes above Refineries and POCOs), the tool starts an eviction assessment. It compares the corporation's established pre-loss baseline activity with post-loss activity and observation coverage across multi-week windows. The outcome is deliberately cautious: a structure loss is displayed immediately, but eviction is only labelled possible or likely after sustained supporting evidence, automatically demoting stale corporate home inferences for affected characters.

The project is intentionally narrow and resource-bounded. It analyzes public wormhole combat only: no k-space analysis, no private structure discovery, no ESI structure inventories, no per-entity ESI spam during ingestion, and no publication of private character locations. High-volume combat data is kept in a rolling partitioned window while compact residency and eviction histories are preserved long-term, keeping disk usage small and flat over time.

