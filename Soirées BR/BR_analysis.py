"""Collecte les combats des soirées et calcule les classements décrits dans le README.

Aucune authentification requise, sauf en cas de combat avec trophée secret qu'il faudra alors vérifier manuellement."""

import json
import os
import time
from copy import deepcopy
from typing import Any, Literal, TypedDict, cast
import requests

# Collecte sans authentification ; tous les délais sont en secondes.
API_BASE: str = "https://leekwars.com/api"
REQUEST_TIMEOUT: float = 10.0
DELAY_OK: float = 0.3
DELAY_ERROR: float = 1.0
MAX_RETRIES: int = 3 # Nombre total de tentatives par combat.
CHECKPOINT_INTERVAL: int = 500 # Sauvegarde aux identifiants multiples de cette valeur.
DOWNLOAD_RANGE: tuple[int, int] = (55962233, 55968338)  # Bornes incluses.
RAW_DATA_OUTPUT_PATH: str = "BRs_raw_data_2026_12_16.json"
RESULTS_OUTPUT_PATH: str = "past_BR_results.json"
ERROR_LOG_PATH: str = "errors.log"

# Codes du protocole de l'API Leek Wars.
FIGHT_CONTEXT_GARDEN: int = 2
FIGHT_TYPE_BATTLE_ROYALE: int = 3
FIGHT_TYPE_WAR: int = 5
FIGHT_TYPE_COLOSSUS: int = 7
FIGHT_TYPE_CHEST_HUNT: int = 6
WINNER_TEAM_1: int = 1
WINNER_TEAM_2: int = 2
ENTITY_LEEK: int = 0
ENTITY_CHEST: int = 3
ACTION_LEEK_TURN: int = 7 # [type, identifiant local du joueur, ...]
ACTION_USE_CHIP: int = 12 # [type, template de la puce, cellule, résultat]
ACTION_SET_WEAPON: int = 13 # [type, template de l'arme]
ACTION_USE_WEAPON: int = 16 # [type, cellule, résultat]

AUTHORIZED_FIGHT_TYPES: set[int] = {FIGHT_TYPE_BATTLE_ROYALE, FIGHT_TYPE_WAR, FIGHT_TYPE_CHEST_HUNT, FIGHT_TYPE_COLOSSUS}
CHESTS_KEY: str = "Coffres"
BuildType = Literal["impose", "libre"]
IMPOSED_BUILD_RANGES: tuple[tuple[int, int], ...] = ((51308657, 51309148),(53894727, 53895423))
FREE_BUILD_RANGES: tuple[tuple[int, int], ...] = ((53895424, 53896732), DOWNLOAD_RANGE)
BUILD_RANGES: dict[BuildType, tuple[tuple[int, int], ...]] = {
    "impose": IMPOSED_BUILD_RANGES,
    "libre": FREE_BUILD_RANGES,
}

# Règles de la soirée : identifiants "template" des items, pas les constantes WEAPON_*/CHIP_*.
# cf. /weapon/get-all et /chip/get-all.
AUTHORIZED_WEAPONS: set[int] = {
    8,  # flame_thrower
    16, # axe
    17, # j_laser
    18, # illicit_grenade_launcher
}
AUTHORIZED_CHIPS: set[int] = {
    35,  # rage
    36,  # liberation
    39,  # inversion
    45,  # lightning_bulb
    47,  # remission
    52,  # loam
    58,  # soporific
    65,  # mirror
    66,  # ferocity
    71,  # punishment
    82,  # wizardry
    86,  # desintegration
    94,  # serum
    97,  # arsenic
    100, # manumission
}
# Plafonds des caractéristiques initiales ; les valeurs inférieures sont acceptées.
# La résistance n'est pas contrôlée : elle n'influe pas avec les équipements autorisés de cette soirée.
CARACS: dict[str, int] = {
    "life": 2190, "strength": 0, "wisdom": 470, "agility": 325,
    "frequency": 130, "science": 380, "magic": 300, "tp": 22, "mp": 6,
}

ELO_INITIAL: float = 1500.0
ELO_K_FACTOR: float = 15.0
ELO_SCALE: float = 400.0
ELO_LOGISTIC_BASE: float = 10.0
ELO_DISPLAY_PRECISION: int = 2

class Scores(TypedDict):
    ELOs: dict[str, float]
    COUNT: dict[str, int]
    WINS: dict[str, int]

class Farmer(TypedDict):
    id: int
    name: str

# Comptes secondaires observés dans les archives, d'après farmer/get.
REFRESH_LINKED_ACCOUNTS: bool = True
MAIN_ACCOUNTS: dict[int, Farmer] = {
    32079: {"id": 16963, "name": "Sycareus"},
    50168: {"id": 34958, "name": "tagadanar"},
    122557: {"id": 34958, "name": "tagadanar"},
    62012: {"id": 58516, "name": "Mageas"},
    67497: {"id": 58516, "name": "Mageas"},
    99628: {"id": 87938, "name": "hypernavet"},
    123228: {"id": 87938, "name": "hypernavet"},
    127563: {"id": 66495, "name": "OPM"},
}

class FightLeek(TypedDict):
    id: int
    name: str
    level: int
    farmer: int

class FightChest(TypedDict):
    id: int
    name: str
    chest: bool
    chest_type: int

class TrophyAward(TypedDict):
    farmer: Farmer
    trophy: int
    name: str

class FightData(TypedDict):
    id: int
    type: int
    context: int
    winner: int
    leeks1: list[FightLeek | FightChest]
    leeks2: list[FightLeek | FightChest]
    farmers1: dict[str, Farmer] | list[Farmer]
    farmers2: dict[str, Farmer] | list[Farmer]
    data: dict[str, Any]
    trophies: list[TrophyAward]
    report: Any

class PairStats(TypedDict):
    FIGHTS: int
    WINS: int

WarPairs = dict[str, dict[str, PairStats]]

class SavedResults(TypedDict):
    RANKINGS: dict[str, Scores]
    PARTICIPANT_NAMES: dict[str, str]
    WAR_ALLIES: WarPairs
    WAR_ENEMIES: WarPairs

class RankingDefinition(TypedDict):
    key: str
    title: str
    fight_type: int | None
    build_type: BuildType

RANKING_DEFINITIONS: tuple[RankingDefinition, ...] = (
    {"key": "general_impose", "title": "Général — build imposé", "fight_type": None, "build_type": "impose"},
    {"key": "guerre_impose", "title": "Guerre — build imposé", "fight_type": FIGHT_TYPE_WAR, "build_type": "impose"},
    {"key": "br_impose", "title": "BR — build imposé", "fight_type": FIGHT_TYPE_BATTLE_ROYALE, "build_type": "impose"},
    {"key": "colosse_impose", "title": "Colosse — build imposé", "fight_type": FIGHT_TYPE_COLOSSUS, "build_type": "impose"},
    {"key": "chasse_coffres_impose", "title": "Chasse aux coffres — build imposé", "fight_type": FIGHT_TYPE_CHEST_HUNT, "build_type": "impose"},
    {"key": "general_libre", "title": "Général — build libre", "fight_type": None, "build_type": "libre"},
    {"key": "guerre_libre", "title": "Guerre — build libre", "fight_type": FIGHT_TYPE_WAR, "build_type": "libre"},
    {"key": "br_libre", "title": "BR — build libre", "fight_type": FIGHT_TYPE_BATTLE_ROYALE, "build_type": "libre"},
    {"key": "colosse_libre", "title": "Colosse — build libre", "fight_type": FIGHT_TYPE_COLOSSUS, "build_type": "libre"},
    {"key": "chasse_coffres_libre", "title": "Chasse aux coffres — build libre", "fight_type": FIGHT_TYPE_CHEST_HUNT, "build_type": "libre"},
)
RANKING_KEY_BY_TYPE_AND_BUILD: dict[tuple[int | None, BuildType], str] = {
    (definition["fight_type"], definition["build_type"]): definition["key"]
    for definition in RANKING_DEFINITIONS
}

RESULTS_PATH: str = RESULTS_OUTPUT_PATH # Résultats à reprendre ; vide pour repartir de zéro.
DATA_PATH: str = ""  # Archive déjà filtrée ; vide pour télécharger DOWNLOAD_RANGE.
results_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), RESULTS_PATH)
if RESULTS_PATH:
    with open(results_path, "r", encoding="utf-8") as f:
        past_results: SavedResults = cast(SavedResults, json.load(f))
    SCORES: dict[str, Scores] = past_results["RANKINGS"]
    PARTICIPANT_NAMES: dict[str, str] = past_results["PARTICIPANT_NAMES"]
else:
    SCORES = {definition["key"]: Scores(ELOs={}, COUNT={}, WINS={}) for definition in RANKING_DEFINITIONS}
    PARTICIPANT_NAMES = {}
WAR_ALLIES: WarPairs = {}
WAR_ENEMIES: WarPairs = {}
PREVIOUS_SCORES: dict[str, Scores] = deepcopy(SCORES)
TOTAL_TROPHIES: int = 0 # Totaux de cette exécution uniquement.
TOTAL_CHESTS: int = 0
CHESTS_OUTSIDE_HUNTS: int = 0
TROPHIES_BY_FARMER: dict[str, dict[str, str]] = {}

SINGLE_FIGHT_BY_FARMER: dict[str, int | None] = {}


def refresh_linked_accounts(ids: set[int]) -> None:
    """Consulte chaque profil public une fois avant le calcul des scores."""
    with requests.Session() as session:
        for farmer_id in sorted(ids):
            response = session.get(f"{API_BASE}/farmer/get/{farmer_id}", timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            links = response.json()["farmer"]["linked_accounts"]
            main = next((account for account in (links or []) if account["main"]), None)
            if main and main["id"] != farmer_id:
                MAIN_ACCOUNTS[farmer_id] = {"id": main["id"], "name": main["name"]}
            else:
                MAIN_ACCOUNTS.pop(farmer_id, None)
            time.sleep(DELAY_OK)


def get_fight_data(fight_id: int) -> FightData:
    """Télécharge un rapport public."""
    response: requests.Response = requests.get(
        f"{API_BASE}/fight/get/{fight_id}", timeout=REQUEST_TIMEOUT
    )
    if response.status_code >= 400:
        raise requests.HTTPError(
            f"HTTP {response.status_code} {response.reason} for url: {response.url}\n"
            f"Response body: {response.text}",
            response=response,
        )
    return cast(FightData, response.json())


def validate_build_ranges() -> None:
    """Vérifie que les plages inclusives sont valides et disjointes."""
    ranges: list[tuple[int, int, BuildType]] = []
    for build_type, build_ranges in BUILD_RANGES.items():
        for start_id, end_id in build_ranges:
            if start_id > end_id:
                raise ValueError(f"Plage d'IDs inversée pour le build {build_type} : {start_id}-{end_id}")
            for previous_start, previous_end, previous_build in ranges:
                if start_id <= previous_end and previous_start <= end_id:
                    raise ValueError(
                        f"Plages d'IDs chevauchantes entre les builds {previous_build} et {build_type}."
                    )
            ranges.append((start_id, end_id, build_type))


def get_build_type(fight_id: int) -> BuildType:
    """Associe un combat à l'unique build couvrant son ID."""
    matching_builds: list[BuildType] = [
        build_type
        for build_type, build_ranges in BUILD_RANGES.items()
        if any(start_id <= fight_id <= end_id for start_id, end_id in build_ranges)
    ]
    if len(matching_builds) != 1:
        raise ValueError(f"L'ID de combat {fight_id} doit appartenir à une seule plage de build.")
    return matching_builds[0]

def check_items(actions: list[list[Any]], player_ids: set[int]) -> bool:
    """Vérifie les équipements utilisés par les joueurs, hors invocations et coffres."""
    forbidden_weapon: dict[int, bool] = {player_id: False for player_id in player_ids}
    active_entity: int | None = None
    # L'inventaire et les effets passifs des armes oubliées ne sont pas contrôlés.
    for action in actions:
        action_type = action[0]
        if action_type == ACTION_LEEK_TURN:
            active_entity = action[1]
        elif active_entity is not None and active_entity in forbidden_weapon:
            if action_type == ACTION_SET_WEAPON:
                forbidden_weapon[active_entity] = action[1] not in AUTHORIZED_WEAPONS
            elif action_type == ACTION_USE_WEAPON:
                if forbidden_weapon[active_entity]:
                    return False
            elif action_type == ACTION_USE_CHIP:
                if action[1] not in AUTHORIZED_CHIPS:
                    return False
    return True

def is_garden_fight(data: FightData) -> bool:
    """Retient les quatre modes autorisés dans le contexte du potager."""
    return data["type"] in AUTHORIZED_FIGHT_TYPES and data["context"] == FIGHT_CONTEXT_GARDEN


def is_valid_imposed_build(data: FightData) -> bool:
    """Vérifie les caractéristiques initiales et les objets utilisés en build imposé."""
    # La RAM et les cœurs ne sont pas contrôlés.
    exempt_farmer_ids: set[int] = {
        farmer["id"]
        for farmers in (data["farmers1"], data["farmers2"])
        for farmer in (farmers.values() if isinstance(farmers, dict) else farmers)
        if farmer["name"] == "Legumatore"
    }
    player_ids: set[int] = set()
    for leek in data["data"]["leeks"]:
        if leek["type"] != ENTITY_LEEK:
            continue
        if leek["level"] < 99 or leek["farmer"] in exempt_farmer_ids:
            continue
        player_ids.add(leek["id"])
        for carac, maximum in CARACS.items():
            if leek[carac] > maximum:
                return False
    actions: list[list[Any]] = cast(list[list[Any]], data["data"]["actions"])
    return check_items(actions, player_ids)

def get_fights_data(
    start_id: int,
    end_id: int,
    save_path: str = RAW_DATA_OUTPUT_PATH,
    error_log_path: str = ERROR_LOG_PATH,
) -> dict[int, FightData]:
    """Télécharge les combats concernés et sauvegarde les rapports sans leurs actions."""
    saved_fights: dict[int, FightData] = {}
    error_log: list[tuple[int, str]] = []
    for fight_id in range(start_id, end_id + 1):
        last_error: str = ""
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                data: FightData = get_fight_data(fight_id)
            except requests.RequestException as error:
                last_error = str(error)
                print(f"[{fight_id}] Tentative {attempt}/{MAX_RETRIES} : {last_error}")
                if attempt < MAX_RETRIES:
                    time.sleep(DELAY_ERROR)
            else:
                break
        else:
            error_log.append((fight_id, last_error))
            continue

        time.sleep(DELAY_OK)
        if is_garden_fight(data):
            build_type: BuildType = get_build_type(fight_id)
            if build_type == "libre" or is_valid_imposed_build(data):
                data["data"]["map"] = None
                data["data"]["ops"] = None
                data["data"]["actions"] = None # Vérifiées en build imposé, mais volumineuses.
                data["report"] = None
                saved_fights[fight_id] = data
        if fight_id % CHECKPOINT_INTERVAL == 0:
            with open(save_path, "w", encoding="utf-8") as f:
                json.dump(saved_fights, f, indent=2, ensure_ascii=False)
            print(f"[RECUPERATION DES DONNES] Sauvegarde intermédiaire ({fight_id}/{end_id})")
    with open(save_path, "w", encoding="utf-8") as f:
        json.dump(saved_fights, f, indent=2, ensure_ascii=False)
    print(f"[RECUPERATION DES DONNES] TERMINE - {len(saved_fights)} combats enregistrés.")
    if error_log:
        with open(error_log_path, "w", encoding="utf-8") as f:
            for fight_id, error in error_log:
                f.write(f"{fight_id} : {error}\n")
        print(f"[LOG] {len(error_log)} erreurs trouvées et enregistrées dans {error_log_path}.")
    return saved_fights

def p(diff: float) -> float:
    """Probabilité de victoire attendue pour l'écart ELO du gagnant moins celui du perdant."""
    return 1 / (1 + ELO_LOGISTIC_BASE ** (-diff / ELO_SCALE))

class FightParticipants(TypedDict):
    names: dict[str, str]
    owner_by_leek_id: dict[str, str]
    team1: list[str]
    team2: list[str]


def get_fight_participants(fight_data: FightData) -> FightParticipants:
    """Associe chaque poireau à l'ID et au nom de son éleveur."""
    farmers_by_id: dict[int, Farmer] = {}
    for farmer_group in (fight_data["farmers1"], fight_data["farmers2"]):
        farmers = farmer_group.values() if isinstance(farmer_group, dict) else farmer_group
        for farmer in farmers:
            farmers_by_id[farmer["id"]] = MAIN_ACCOUNTS.get(farmer["id"], farmer)

    names: dict[str, str] = {}
    owner_by_leek_id: dict[str, str] = {}
    team1: list[str] = []
    team2: list[str] = []
    for team, leeks in ((team1, fight_data["leeks1"]), (team2, fight_data["leeks2"])):
        for leek in leeks:
            if "farmer" not in leek:
                continue
            owner = farmers_by_id[leek["farmer"]]
            owner_id = str(owner["id"])
            team.append(owner_id)
            names[owner_id] = owner["name"]
            owner_by_leek_id[str(leek["id"])] = owner_id
    return FightParticipants(
        names=names,
        owner_by_leek_id=owner_by_leek_id,
        team1=team1,
        team2=team2,
    )


def get_fight_results(
    fight_data: FightData,
    participants: FightParticipants,
) -> tuple[list[str], list[str]]:
    """Renvoie les éleveurs et les coffres gagnants et perdants du combat."""
    eligible_leek_ids: set[str] = {
        str(leek["id"])
        for leeks in (fight_data["leeks1"], fight_data["leeks2"])
        for leek in leeks
        if "farmer" in leek
        # and leek["level"] >= 99
        # and participants["names"][participants["owner_by_leek_id"][str(leek["id"])]] != "Legumatore"
    }
    eligible_teams: list[list[str]] = [
        [
            participants["owner_by_leek_id"][str(leek["id"])]
            for leek in leeks if str(leek["id"]) in eligible_leek_ids
        ]
        for leeks in (fight_data["leeks1"], fight_data["leeks2"])
    ]
    team1, team2 = eligible_teams
    dead: dict[str, bool] = cast(dict[str, bool], fight_data["data"]["dead"])
    chest_ids: set[str] = dead.keys() - participants["owner_by_leek_id"].keys()
    chests_alive: bool = any(not dead[chest_id] for chest_id in chest_ids)
    players_alive: bool = any(not dead[leek_id] for leek_id in participants["owner_by_leek_id"])

    if chests_alive and (
        fight_data["type"] == FIGHT_TYPE_CHEST_HUNT
        or (fight_data["type"] != FIGHT_TYPE_BATTLE_ROYALE and not players_alive)
    ):
        return [CHESTS_KEY], team1 + team2

    winners: list[str] = []
    losers: list[str] = []
    if fight_data["type"] in (FIGHT_TYPE_WAR, FIGHT_TYPE_COLOSSUS):
        # Toute l'équipe officiellement gagnante gagne, même ses joueurs morts.
        if fight_data["winner"] == WINNER_TEAM_1:
            # Les coffres sont ajoutés ensuite aux résultats, sans modifier les équipes.
            winners, losers = team1, team2
        elif fight_data["winner"] == WINNER_TEAM_2:
            winners, losers = team2, team1
        else:
            losers = team1 + team2
    else:
        # En BR et en chasse aux coffres, les poireaux survivants gagnent.
        for leek_id, owner_id in participants["owner_by_leek_id"].items():
            if leek_id not in eligible_leek_ids:
                continue
            if dead[leek_id]:
                losers.append(owner_id)
            else:
                winners.append(owner_id)

    if fight_data["type"] == FIGHT_TYPE_BATTLE_ROYALE and chests_alive:
        winners.append(CHESTS_KEY)
    elif chest_ids:
        losers.append(CHESTS_KEY)
    return winners, losers


def update_scores(winners: list[str], losers: list[str], scores: Scores) -> None:
    """Compte chaque poireau séparément et transfère les ELO entre résultats opposés."""
    ELOs, COUNT, WINS = scores["ELOs"], scores["COUNT"], scores["WINS"]
    participants: list[str] = winners + losers
    for participant_id in participants:
        if participant_id not in ELOs:
            ELOs[participant_id] = ELO_INITIAL
            COUNT[participant_id] = 0
            WINS[participant_id] = 0
        COUNT[participant_id] += 1
    if not winners:
        return

    # Calculer toutes les variations à partir des ELO d'avant le combat.
    elo_changes: dict[str, float] = {participant_id: 0.0 for participant_id in participants}
    for winner in winners:
        WINS[winner] += 1
        for loser in losers:
            if winner == loser:
                continue
            elo_diff: float = ELO_K_FACTOR * (1 - p(ELOs[winner] - ELOs[loser]))
            elo_changes[winner] += elo_diff
            elo_changes[loser] -= elo_diff
    for participant_id, change in elo_changes.items():
        ELOs[participant_id] += change


def update_pair(
    pairs: WarPairs,
    participant_id: str,
    partner_id: str,
    participant_won: bool,
) -> None:
    """Ajoute le résultat d'un combat partagé à un partenaire."""
    if participant_id == partner_id:
        return
    partners: dict[str, PairStats] = pairs.setdefault(participant_id, {})
    stats: PairStats = partners.setdefault(partner_id, PairStats(FIGHTS=0, WINS=0))
    stats["FIGHTS"] += 1
    if participant_won:
        stats["WINS"] += 1


def update_war_relationships(fight_data: FightData, participants: FightParticipants) -> None:
    """Ajoute les résultats de guerre de l'exécution courante pour chaque partenaire."""
    team1_won: bool = fight_data["winner"] == WINNER_TEAM_1
    team2_won: bool = fight_data["winner"] == WINNER_TEAM_2
    team1, team2 = participants["team1"], participants["team2"]

    for index, participant_id in enumerate(team1):
        for partner_id in team1[index + 1:]:
            update_pair(WAR_ALLIES, participant_id, partner_id, team1_won)
            update_pair(WAR_ALLIES, partner_id, participant_id, team1_won)
        for opponent_id in team2:
            update_pair(WAR_ENEMIES, participant_id, opponent_id, team1_won)
            update_pair(WAR_ENEMIES, opponent_id, participant_id, team2_won)

    for index, participant_id in enumerate(team2):
        for partner_id in team2[index + 1:]:
            update_pair(WAR_ALLIES, participant_id, partner_id, team2_won)
            update_pair(WAR_ALLIES, partner_id, participant_id, team2_won)


def analyse_fight(fight_data: FightData) -> None:
    """Met à jour les classements, les relations de guerre et les trophées."""
    global TOTAL_TROPHIES, TOTAL_CHESTS, CHESTS_OUTSIDE_HUNTS
    build_type: BuildType = get_build_type(fight_data["id"])
    participants: FightParticipants = get_fight_participants(fight_data)
    PARTICIPANT_NAMES.update(participants["names"])

    for owner_id in participants["owner_by_leek_id"].values():
        SINGLE_FIGHT_BY_FARMER[owner_id] = None if owner_id in SINGLE_FIGHT_BY_FARMER else fight_data["id"]

    TOTAL_TROPHIES += len(fight_data["trophies"])
    for trophy in fight_data["trophies"]:
        farmer = MAIN_ACCOUNTS.get(trophy["farmer"]["id"], trophy["farmer"])
        farmer_id = str(farmer["id"])
        PARTICIPANT_NAMES[farmer_id] = farmer["name"]
        trophies: dict[str, str] = TROPHIES_BY_FARMER.setdefault(farmer_id, {})
        trophy_id: str = str(trophy["trophy"])
        trophies[trophy_id] = trophy["name"]

    chests = sum(entity["type"] == ENTITY_CHEST for entity in fight_data["data"]["leeks"])
    TOTAL_CHESTS += chests
    if chests and fight_data["type"] != FIGHT_TYPE_CHEST_HUNT:
        CHESTS_OUTSIDE_HUNTS += chests
        print(f"Combat {fight_data['id']} : {chests} coffre{'s' if chests > 1 else ''}")

    winners, losers = get_fight_results(fight_data, participants)
    ranking_keys: tuple[str, str] = (
        RANKING_KEY_BY_TYPE_AND_BUILD[(None, build_type)],
        RANKING_KEY_BY_TYPE_AND_BUILD[(fight_data["type"], build_type)],
    )
    if CHESTS_KEY in winners or CHESTS_KEY in losers:
        PARTICIPANT_NAMES[CHESTS_KEY] = CHESTS_KEY
    for ranking_key in ranking_keys:
        update_scores(winners, losers, SCORES[ranking_key])
    if fight_data["type"] == FIGHT_TYPE_WAR:
        update_war_relationships(fight_data, participants)


def signed_integer(value: int) -> str:
    return f"{value:+d}"


def print_scores(title: str, scores: Scores, previous_scores: Scores) -> None:
    """Affiche les scores par ELO, avec leur évolution depuis le lancement précédent."""
    ELOs, COUNT, WINS = scores["ELOs"], scores["COUNT"], scores["WINS"]
    previous_ELOs = previous_scores["ELOs"]
    previous_COUNT = previous_scores["COUNT"]
    previous_WINS = previous_scores["WINS"]
    print(title)
    if not ELOs:
        print("Aucun combat comptabilisé.")
        return

    participant_ids: list[str] = sorted(
        ELOs,
        key=lambda participant_id: (
            -ELOs[participant_id],
            PARTICIPANT_NAMES[participant_id].casefold(),
            participant_id,
        ),
    )
    max_length: int = max(
        len(f"{PARTICIPANT_NAMES[participant_id]} [{participant_id}]")
        if participant_id != CHESTS_KEY
        else len(CHESTS_KEY)
        for participant_id in participant_ids
    )
    print(f"""{"Éleveur".ljust(max_length)} | ELO (écart)       | Combats (écart) | Victoires (écart)""")
    for participant_id in participant_ids:
        display_name: str = (
            CHESTS_KEY
            if participant_id == CHESTS_KEY
            else f"{PARTICIPANT_NAMES[participant_id]} [{participant_id}]"
        )
        current_elo: float = ELOs[participant_id]
        previous_elo: float = previous_ELOs.get(participant_id, ELO_INITIAL)
        elo_delta: float = current_elo - previous_elo
        fight_delta: int = COUNT[participant_id] - previous_COUNT.get(participant_id, 0)
        win_delta: int = WINS[participant_id] - previous_WINS.get(participant_id, 0)
        print(
            f"{display_name.ljust(max_length)} | "
            f"{current_elo:7.2f} ({elo_delta:+.2f}) | "
            f"{COUNT[participant_id]:7d} ({signed_integer(fight_delta):>4}) | "
            f"{WINS[participant_id]:10d} ({signed_integer(win_delta):>4})"
        )


def get_partner_rank(
    participant_id: str,
    pairs: WarPairs,
    best: bool,
) -> tuple[str, float, int, int] | None:
    """Sélectionne le partenaire au meilleur ou au pire taux, puis aux égalités."""
    partner_stats: dict[str, PairStats] = pairs.get(participant_id, {})
    if not partner_stats:
        return None

    def sort_key(item: tuple[str, PairStats]) -> tuple[float, int, int]:
        partner_id, stats = item
        rate: float = stats["WINS"] / stats["FIGHTS"]
        return (
            -rate if best else rate,
            -stats["FIGHTS"],
            int(partner_id),
        )

    partner_id, stats = min(partner_stats.items(), key=sort_key)
    rate = stats["WINS"] / stats["FIGHTS"]
    return partner_id, rate, stats["WINS"], stats["FIGHTS"]


def format_partner(partner: tuple[str, float, int, int] | None) -> str:
    if partner is None:
        return "—"
    partner_id, rate, wins, fights = partner
    return (
        f"{PARTICIPANT_NAMES[partner_id]} [{partner_id}] "
        f"{rate:.1%} ({wins}/{fights})"
    )


def print_war_relationships() -> None:
    """Affiche les relations des guerres traitées pendant l'exécution courante."""
    participant_ids: set[str] = WAR_ALLIES.keys() | WAR_ENEMIES.keys()
    print("Relations de guerre — exécution courante, builds imposé et libre combinés")
    if not participant_ids:
        print("Aucune guerre comptabilisée.")
        return

    for participant_id in sorted(
        participant_ids,
        key=lambda key: (PARTICIPANT_NAMES[key].casefold(), int(key)),
    ):
        best_ally: tuple[str, float, int, int] | None = get_partner_rank(
            participant_id, WAR_ALLIES, best=True
        )
        worst_ally: tuple[str, float, int, int] | None = get_partner_rank(
            participant_id, WAR_ALLIES, best=False
        )
        best_enemy: tuple[str, float, int, int] | None = get_partner_rank(
            participant_id, WAR_ENEMIES, best=True
        )
        worst_enemy: tuple[str, float, int, int] | None = get_partner_rank(
            participant_id, WAR_ENEMIES, best=False
        )
        name: str = f"{PARTICIPANT_NAMES[participant_id]} [{participant_id}]"
        print(
            f"{name}: meilleur allié {format_partner(best_ally)} ; "
            f"pire allié {format_partner(worst_ally)} ; "
            f"meilleur ennemi {format_partner(best_enemy)} ; "
            f"pire ennemi {format_partner(worst_enemy)}"
        )


def print_trophies() -> None:
    """Affiche le total de l'exécution et les trophées obtenus par éleveur."""
    print(f"Nombre de trophées obtenus pendant cette exécution : {TOTAL_TROPHIES}")
    for farmer_id in sorted(
        TROPHIES_BY_FARMER,
        key=lambda key: (PARTICIPANT_NAMES[key].casefold(), int(key)),
    ):
        name: str = f"{PARTICIPANT_NAMES[farmer_id]} [{farmer_id}]"
        print(name)
        for trophy_id, trophy_name in sorted(
            TROPHIES_BY_FARMER[farmer_id].items(),
            key=lambda item: (item[1], int(item[0])),
        ):
            print(f"  {trophy_name} (#{trophy_id})")


def main() -> None:
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    validate_build_ranges()

    fights: dict[str, FightData] | dict[int, FightData]
    if DATA_PATH:
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            fights = cast(dict[str, FightData], json.load(f))
    else:
        fights = get_fights_data(*DOWNLOAD_RANGE)

    if REFRESH_LINKED_ACCOUNTS:
        ids = {leek["farmer"] for fight in fights.values()
               for team in (fight["leeks1"], fight["leeks2"]) for leek in team if "farmer" in leek}
        ids.update(int(key) for key in PARTICIPANT_NAMES if key != CHESTS_KEY)
        ids.update(MAIN_ACCOUNTS)
        refresh_linked_accounts(ids)
    if any(str(key) in PARTICIPANT_NAMES for key in MAIN_ACCOUNTS):
        raise ValueError("Comptes secondaires dans les scores sauvegardés. Rejouez les archives depuis zéro.")

    for fight_data in fights.values(): # L'ordre des combats influence les ELO.
        analyse_fight(fight_data)

    for definition in RANKING_DEFINITIONS:
        print()
        print_scores(
            definition["title"],
            SCORES[definition["key"]],
            PREVIOUS_SCORES[definition["key"]],
        )

    print()
    tourists = [key for key, fight_id in SINGLE_FIGHT_BY_FARMER.items() if fight_id is not None]
    print(f"Touristes de cette exécution ({len(tourists)})")
    for key in sorted(tourists, key=lambda k: PARTICIPANT_NAMES[k].casefold()):
        print(f"{PARTICIPANT_NAMES[key]} [{key}] — combat {SINGLE_FIGHT_BY_FARMER[key]}")
    print()
    print_war_relationships()
    print()
    print_trophies()
    print(f"Nombre de coffres apparus : {TOTAL_CHESTS} (dont {CHESTS_OUTSIDE_HUNTS} hors chasses)")

    saved_results: SavedResults = {
        "RANKINGS": SCORES,
        "PARTICIPANT_NAMES": PARTICIPANT_NAMES,
        "WAR_ALLIES": WAR_ALLIES,
        "WAR_ENEMIES": WAR_ENEMIES,
    }
    with open(RESULTS_OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(saved_results, f, indent=4, ensure_ascii=False)


if __name__ == "__main__":
    main()
