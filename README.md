# Python scripts for Leek Wars

This repository provides Python scripts that use the Leek Wars API to
collect public game data and produce statistics for the community.

## Evening fight analysis

[`Soirées BR/BR_analysis.py`](Soir%C3%A9es%20BR/BR_analysis.py) analyses garden
battle royales, wars, chest hunts and colossus fights. It requires Python 3.10+
and `requests`. Run it from the repository root:

```powershell
python -m pip install requests
python "Soirées BR/BR_analysis.py"
```

Configure the constants at the top of the script before running:

- `AUTHORIZED_FIGHT_TYPES`, `AUTHORIZED_WEAPONS`, `AUTHORIZED_CHIPS` and `CARACS`
  define the evening's rules. Item IDs are action **template** IDs, distinct from
  LeekScript's `WEAPON_*` and `CHIP_*` constants; each allowed ID has its API name
  beside it. Characteristics are upper bounds on players' initial stats.
- `RESULTS_PATH` selects the saved scores to continue from. By default it reads
  `past_BR_results.json`; set it to `""` to start from zero. A configured file
  must exist and contain global scores and `BY_TYPE` scores for all four modes.
- `DATA_PATH = ""` prompts for an inclusive range of fight IDs to download and
  filter. Set it to `RAW_DATA_OUTPUT_PATH` to replay the local archive instead.
  Archives are already filtered and are replayed as-is, even if the rules change.

The script checks players' weapon and chip use, but does not check summons' or
chests' actions. It does not verify unused
equipment, forgotten-weapon passive effects, RAM or cores. Resistance is
deliberately unrestricted for the current evening because its allowed equipment
does not use it; reconsider this if the allowed equipment changes.

### Scores and winners

- In battle royales, surviving players win. In wars and colossus fights, all
  players in the officially winning team win, including its dead players.
- Chests form one opponent, `Coffres`, with one participation per fight containing
  chests. They win a chest hunt if at least one chest survives, and another mode
  only if a chest survives and no player survives. Otherwise they lose. When
  chests win, all players lose; when every chest is dead in a chest hunt, surviving
  players win.
- Every participant is counted, even without a winner. Without a winner, existing
  ELOs stay unchanged and nobody gains a victory. New participants start at
  `ELO_INITIAL` (1500).
- Each winner/loser pair transfers `ELO_K_FACTOR * (1 - p)` points from the loser
  to the winner. `p = 1 / (1 + ELO_LOGISTIC_BASE ** (-difference / ELO_SCALE))`,
  where `difference` is the winner's pre-fight ELO minus the loser's. Defaults
  are K = 15, base = 10 and scale = 400. All pairs use pre-fight ratings; transfers
  accumulate, so 15 is a bound per pair, not per fight.

The script maintains independent overall and per-mode rankings. Participants
are identified by their displayed names, so renaming a leek changes its entry.
Downloaded fights are processed by ascending ID; archive fights follow their
JSON insertion order. Fight order affects ELOs.

### Saved files

Paths are relative to the script's directory when it is run directly:

- `RAW_DATA_OUTPUT_PATH` (`BRs_raw_data.json`) is overwritten when downloading.
  It retains accepted fights but discards actions, the map, operation counts and
  the report. Intermediate saves occur at IDs divisible by `CHECKPOINT_INTERVAL`
  (500), when the report was retrieved successfully.
- `RESULTS_OUTPUT_PATH` (`past_BR_results.json`) is overwritten with the updated
  global and per-mode scores after each run, regardless of the input paths.
- `ERROR_LOG_PATH` (`errors.log`) lists reports unavailable after `MAX_RETRIES`
  attempts. It is rewritten only when retrieval errors occurred in this run.

When continuing saved scores, process only fights not already counted: aggregate
scores do not store fight IDs or detect duplicates. For a complete local replay,
set `RESULTS_PATH = ""` and `DATA_PATH = RAW_DATA_OUTPUT_PATH`. The displayed
trophy and chest totals cover the current run only; chest totals count individual
chests that appeared, whether opened or not.

## API usage and Terms of Use

The [Leek Wars Terms of Use](https://leekwars.com/conditions) now explicitly
allow automation, including through the public API and the official MCP
server. Third-party scripts are therefore no longer described as merely
tolerated: creating, using and distributing them is allowed within the
limits set out in the terms.

The scripts in this repository fit that permitted use:

- They access information publicly exposed by the API, without authentication.
- They analyse game data locally rather than controlling player accounts.
- They do not exploit bugs, bypass game restrictions or provide prohibited
  advantages.
- They do not automate farming or acquire in-game resources.

Their purpose is to provide useful statistics and analysis tools for the
whole community. They have also been shared on the
[official forum](https://leekwars.com/forum/category-6/topic-10448/page-7#message-69207),
where the discussion provides context about their use.

The absence of authentication is not, by itself, a guarantee that every
possible use is permitted. Users must still avoid excessive request volumes,
respect other players' privacy and comply with the current Terms of Use.
Leek Wars may restrict API access if its use disrupts the service.

These scripts are community-maintained and are not official Leek Wars tools.

## Official resources

Leek Wars provides [API documentation](https://leekwars.com/help/api) and an
[official MCP server](https://www.npmjs.com/package/@leek-wars/mcp).
The [combat action documentation](https://leekwars.com/encyclopedia/fr/Documentation_sur_le_retour_des_API)
also explains how to interpret fight reports.
