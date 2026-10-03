# Python scripts for Leek Wars

This repository provides Python tools for the Leek Wars community: one to
analyse public fight data and one to maintain arena registrations for configured
accounts.

The fight analysis script uses public data without authentication. The arena
registration script requires an API key for each account and documents this at
the beginning of its source file.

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
- `IMPOSED_BUILD_RANGES` and `FREE_BUILD_RANGES` classify fights by inclusive ID
  ranges. Keep them disjoint and add every new event range before collecting or
  replaying its fights. Imposed fights are checked against the rules above; free
  fights are not checked against those build limits.
- `MAX_RETRIES` sets the number of attempts for each fight report. Failed
  downloads are logged and the downloader continues with the next fight.
- `RESULTS_PATH` selects the saved scores to continue from. By default it reads
  `past_BR_results.json`; set it to `""` to start from zero. A configured file
  must use the current schema with all ten rankings and participant IDs.
- `DATA_PATH` selects the input. It defaults to `RAW_DATA_OUTPUT_PATH` to replay
  the local archive. Set it to `""` to enter an inclusive range of fight IDs to
  download and filter. Archives are already filtered and are replayed as-is, but
  each fight ID still needs a configured build range.

The script checks players' weapon and chip use, but does not check summons' or
chests' actions. It does not verify unused
equipment, forgotten-weapon passive effects, RAM or cores. Resistance is
deliberately unrestricted for the current evening because its allowed equipment
does not use it; reconsider this if the allowed equipment changes.

### Scores and winners

- In battle royales, surviving players win. In wars and colossus fights, all
  players in the officially winning team win, including its dead players.
- Chests form one opponent, `Coffres`, with one participation per fight containing
  chests. In a BR, surviving chests and surviving players all win. In a chest hunt,
  surviving chests win and all players lose; if every chest dies, surviving players
  win. In wars and colossus fights, chests win only if one survives and no player
  survives.
- Every participant is counted, even without a winner. Without a winner, existing
  ELOs stay unchanged and nobody gains a victory. New participants start at
  `ELO_INITIAL` (1500).
- Each winner/loser pair transfers `ELO_K_FACTOR * (1 - p)` points from the loser
  to the winner. `p = 1 / (1 + ELO_LOGISTIC_BASE ** (-difference / ELO_SCALE))`,
  where `difference` is the winner's pre-fight ELO minus the loser's. Defaults
  are K = 15, base = 10 and scale = 400. All pairs use pre-fight ratings; transfers
  accumulate, so 15 is a bound per pair, not per fight.

The script maintains ten independent rankings: general, war, BR, colossus and
chest hunt, each split by build. Participants are keyed by breeder ID and shown
with the breeder's name. Rankings display ELO, fights and wins with their changes
since the saved results were loaded. War partner rates use only wars processed
in the current run and combine both builds; ties count as played fights without
adding a win. Downloaded fights are processed by
ascending ID; archive fights follow their JSON insertion order. Fight order
affects ELOs.

### Saved files

Paths are relative to the script's directory when it is run directly:

- `RAW_DATA_OUTPUT_PATH` (`BRs_raw_data.json`) is overwritten when downloading.
  It retains accepted fights but discards actions, the map, operation counts and
  the report. Intermediate saves occur at IDs divisible by `CHECKPOINT_INTERVAL`
  (500).
- `RESULTS_OUTPUT_PATH` (`past_BR_results.json`) is overwritten with the updated
  rankings, participant names and war partner statistics from the current run,
  regardless of the input paths. War partner statistics start empty on every run
  and are not loaded from the previous results file.
- `ERROR_LOG_PATH` (`errors.log`) is rewritten when report downloads fail after
  all attempts. Entries include the fight ID and API or connection error, with
  the response body for HTTP errors.

When continuing saved scores, process only fights not already counted: aggregate
scores do not store fight IDs or detect duplicates. For a complete local replay,
set `RESULTS_PATH = ""` and `DATA_PATH = RAW_DATA_OUTPUT_PATH`. The displayed
trophy details and totals cover the current run only. Chest totals count
individual chests that appeared, whether opened or not.

## Continuous arena registration

Copy `keys.env.example` to `keys.env` and replace the placeholders. For each
account, repeat its prefix on two lines: the API key first, then the leek ID.
`keys.env` is ignored by Git. Run the script from the repository root:

```powershell
Copy-Item keys.env.example keys.env
python -m pip install requests
python "Soirées BR/register_arena_br.py"
```

Set `REQUESTED_MODE` in the script to `"Battle Royale"` or `"War"` (Guerre). It
keeps running, checks accounts in sequence, and limits all API requests to one
per second total. Each check sends a status `GET`; if an account is no longer
registered, a separate registration `POST` is sent through the same limit.
Press `Ctrl+C` to stop it.

## API usage and Terms of Use

The [Leek Wars Terms of Use](https://leekwars.com/conditions) allow automation
through external tools, subject to their limits. The scripts here use the API
in different ways:

- The analysis script downloads public fight reports without authentication
  and processes them locally.
- The arena registration helper uses each configured account's API key to
  check its registration and register it when needed. It does not automate
  fights, farming or resource acquisition.

Use only credentials for accounts you are authorized to manage. Avoid excessive
request volumes, respect other players' privacy and follow the current Terms of
Use. Leek Wars may restrict API access if its use disrupts the service.

These community-maintained tools provide fight analysis and arena registration
support. The analysis script has also been shared on the
[official forum](https://leekwars.com/forum/category-6/topic-10448/page-7#message-69207),
where the discussion provides context about its use.

These scripts are community-maintained and are not official Leek Wars tools.

## Official resources

Leek Wars provides [API documentation](https://leekwars.com/help/api) and an
[official MCP server](https://www.npmjs.com/package/@leek-wars/mcp).
The [combat action documentation](https://leekwars.com/encyclopedia/fr/Documentation_sur_le_retour_des_API)
also explains how to interpret fight reports.
