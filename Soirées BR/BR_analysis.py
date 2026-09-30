"""Collecte les combats des soirées et calcule les classements décrits dans le README."""

import requests
import json
import os
import time
from http import HTTPStatus
from typing import Any, TypedDict

# Collecte sans authentification ; tous les délais sont en secondes.
API_BASE: str = "https://leekwars.com/api"
REQUEST_TIMEOUT: float = 10.0
DELAY_OK: float = 0.01
DELAY_ERROR: float = 0.10
MAX_RETRIES: int = 3 # Nombre total de tentatives par combat.
CHECKPOINT_INTERVAL: int = 500 # Sauvegarde aux identifiants multiples de cette valeur.
RAW_DATA_OUTPUT_PATH: str = "BRs_raw_data.json"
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
FIGHT_TYPE_NAMES: dict[int, str] = {
    FIGHT_TYPE_BATTLE_ROYALE: "Battle royale",
    FIGHT_TYPE_WAR: "Guerre",
    FIGHT_TYPE_CHEST_HUNT: "Chasse aux coffres",
    FIGHT_TYPE_COLOSSUS: "Colosse",
}
CHESTS_NAME: str = "Coffres"

# Règles de la soirée : identifiants "template" des actions, pas les constantes WEAPON_*/CHIP_*.
# Les noms ci-dessous sont ceux de /weapon/get-all et /chip/get-all.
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
ELO_K_FACTOR: float = 15.0 # Coefficient par confrontation gagnant/perdant.
ELO_SCALE: float = 400.0 # Écart d'ELO donnant un rapport de probabilités ELO_LOGISTIC_BASE contre 1.
ELO_LOGISTIC_BASE: float = 10.0
ELO_DISPLAY_PRECISION: int = 2

class Scores(TypedDict):
    ELOs: dict[str, float]
    COUNT: dict[str, int]
    WINS: dict[str, int]

class SavedResults(Scores):
    BY_TYPE: dict[str, Scores]

RESULTS_PATH: str = RESULTS_OUTPUT_PATH # Résultats à reprendre ; vide pour repartir de zéro.
DATA_PATH: str = "" # Archive déjà filtrée ; vide pour télécharger une plage d'identifiants.
results_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), RESULTS_PATH)
if RESULTS_PATH:
    with open(results_path, "r", encoding="utf-8") as f:
        past_results: SavedResults = json.load(f)
    COUNT: dict[str, int] = past_results["COUNT"]
    WINS: dict[str, int] = past_results["WINS"]
    ELOs: dict[str, float] = past_results["ELOs"]
    SCORES_BY_TYPE: dict[int, Scores] = {fight_type: past_results["BY_TYPE"][str(fight_type)] for fight_type in FIGHT_TYPE_NAMES}
else:
    COUNT = {}
    WINS = {}
    ELOs = {}
    SCORES_BY_TYPE = {fight_type: Scores(ELOs={}, COUNT={}, WINS={}) for fight_type in FIGHT_TYPE_NAMES}
TOTAL_TROPHIES: int = 0 # Totaux de cette exécution uniquement.
TOTAL_CHESTS: int = 0

def get_fight_data(fight_id: int) -> dict[str, Any] | None:
    """Télécharge un rapport public ; renvoie None après épuisement des tentatives."""
    url = f"{API_BASE}/fight/get/{fight_id}"
    for t in range(MAX_RETRIES):
        try:
            resp = requests.get(url, timeout=REQUEST_TIMEOUT)
            text = resp.text
            if resp.status_code == HTTPStatus.OK:
                return json.loads(text)
            else:
                print(f"[{fight_id}] HTTP {resp.status_code} ({t}/{MAX_RETRIES})")
        except Exception as e:
            print(f"[FIGHT {fight_id}] Erreur de connexion : {e}")
            time.sleep(DELAY_ERROR)
    return None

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

def is_valid_BR(data: dict[str, Any]) -> bool:
    """Filtre le contexte, le mode, les caractéristiques initiales et les utilisations d'objets."""
    if not (data["type"] in AUTHORIZED_FIGHT_TYPES and data["context"] == FIGHT_CONTEXT_GARDEN):
        return False
    # La RAM et les cœurs ne sont pas contrôlés.
    player_ids: set[int] = set()
    for leek in data["data"]["leeks"]:
        if leek["type"] != ENTITY_LEEK:
            continue
        player_ids.add(leek["id"])
        for carac in CARACS.keys():
            if leek[carac] > CARACS[carac]:
                return False
    return check_items(data["data"]["actions"], player_ids)

def get_BRs_data(start_id: int, end_id: int, save_path: str = RAW_DATA_OUTPUT_PATH, log_path: str = ERROR_LOG_PATH) -> dict[int, dict[str, Any]]:
    """Télécharge et filtre une plage inclusive ; sauvegarde les rapports sans leurs actions."""
    all_battle_royale: dict[int, dict[str, Any]] = {}
    error_log: list[tuple[int, str]] = []
    for fight_id in range(start_id, end_id + 1):
        data = get_fight_data(fight_id)
        if data is None:
            error_log.append((fight_id, "No data"))
            continue
        if is_valid_BR(data):
            data["data"]["map"] = None
            data["data"]["ops"] = None
            data["data"]["actions"] = None # Actions vérifiées, mais non conservées car très volumineuses
            data["report"] = None
            all_battle_royale[fight_id] = data
        time.sleep(DELAY_OK)
        if fight_id % CHECKPOINT_INTERVAL == 0:
            with open(save_path, "w", encoding="utf-8") as f:
                json.dump(all_battle_royale, f, indent=2, ensure_ascii=False)
            print(f"[RECUPERATION DES DONNES] Sauvegarde intermédiaire ({fight_id}/{end_id})")
    with open(save_path, "w", encoding="utf-8") as f:
        json.dump(all_battle_royale, f, indent=2, ensure_ascii=False)
    print(f"[RECUPERATION DES DONNES] TERMINE - {len(all_battle_royale)} BR enregistrées.")
    if error_log:
        with open(log_path, "w") as f:
            for entry in error_log:
                f.write(f"{entry[0]} : {entry[1]}\n")
        print(f"[LOG] {len(error_log)} erreurs trouvées et enregistrées dans {log_path}.")
    return all_battle_royale

def p(diff: float) -> float:
    """Probabilité de victoire attendue pour l'écart ELO du gagnant moins celui du perdant."""
    return 1 / (1 + ELO_LOGISTIC_BASE ** (-diff / ELO_SCALE))

def get_fight_results(fight_data: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Renvoie les gagnants et perdants, avec un seul participant pour tous les coffres.

    Un coffre survivant suffit en chasse aux coffres ; dans les autres modes,
    les coffres ne gagnent que si aucun joueur ne survit. Sinon ils sont perdants.
    """
    names: dict[str, str] = {str(leek["id"]): leek["name"] for leek in fight_data["leeks1"] + fight_data["leeks2"]}
    dead: dict[str, bool] = fight_data["data"]["dead"]
    chest_ids: set[str] = dead.keys() - names.keys()
    chests_alive: bool = any(not dead[chest_id] for chest_id in chest_ids)
    players_alive: bool = any(not dead[player_id] for player_id in names)
    if chests_alive and (fight_data["type"] == FIGHT_TYPE_CHEST_HUNT or not players_alive):
        return [CHESTS_NAME], list(names.values())

    winners: list[str] = []
    losers: list[str] = []
    if fight_data["type"] in (FIGHT_TYPE_WAR, FIGHT_TYPE_COLOSSUS):
        team1: list[str] = [leek["name"] for leek in fight_data["leeks1"]]
        team2: list[str] = [leek["name"] for leek in fight_data["leeks2"]]
        # Toute l'équipe gagne, même ses joueurs morts pendant le combat.
        if fight_data["winner"] == WINNER_TEAM_1:
            winners, losers = team1, team2
        elif fight_data["winner"] == WINNER_TEAM_2:
            winners, losers = team2, team1
        else:
            losers = team1 + team2
    else:
        # BR et chasse aux coffres : les survivants gagnent si les coffres n'ont pas gagné.
        for player_id, name in names.items():
            if dead[player_id]:
                losers.append(name)
            else:
                winners.append(name)
    if chest_ids:
        losers.append(CHESTS_NAME)
    return winners, losers

def analyse_BR(fight_data: dict[str, Any]) -> None:
    """Met à jour les scores globaux, ceux du mode et les totaux de cette exécution."""
    global TOTAL_TROPHIES, TOTAL_CHESTS
    TOTAL_TROPHIES += len(fight_data["trophies"])
    for e in fight_data["data"]["leeks"]:
        if e["type"] == ENTITY_CHEST:
            TOTAL_CHESTS += 1
    winners, losers = get_fight_results(fight_data)
    update_scores(winners, losers, Scores(ELOs=ELOs, COUNT=COUNT, WINS=WINS))
    update_scores(winners, losers, SCORES_BY_TYPE[fight_data["type"]])

def update_scores(winners: list[str], losers: list[str], scores: Scores) -> None:
    """Compte les participations et transfère les ELO entre gagnants et perdants.

    Les deux listes contiennent des participants uniques et disjoints.
    Sans gagnant, les ELO existants restent inchangés et aucune victoire n'est ajoutée.
    """
    ELOs, COUNT, WINS = scores["ELOs"], scores["COUNT"], scores["WINS"]
    participants: list[str] = winners + losers
    for name in participants:
        if name not in ELOs:
            ELOs[name] = ELO_INITIAL
            COUNT[name] = 0
            WINS[name] = 0
        COUNT[name] += 1
    if not winners:
        return

    # Calculer toutes les variations à partir des ELO d'avant le combat.
    elo_changes: dict[str, float] = {name: 0.0 for name in participants}
    for winner in winners:
        WINS[winner] += 1
        for loser in losers:
            elo_diff: float = ELO_K_FACTOR * (1 - p(ELOs[winner] - ELOs[loser]))
            elo_changes[winner] += elo_diff
            elo_changes[loser] -= elo_diff
    for name, change in elo_changes.items():
        ELOs[name] += change

def print_scores(title: str, scores: Scores) -> None:
    """Affiche le classement par ELO décroissant et les compteurs cumulés."""
    ELOs, COUNT, WINS = scores["ELOs"], scores["COUNT"], scores["WINS"]
    print(title)
    if not ELOs:
        print("Aucun combat comptabilisé.")
        return

    max_length = max(len(name) for name in ELOs.keys())
    print(f"""{"Poireau".ljust(max_length)} | Talent  | Nb de combats | Nb de victoires""")
    for name in sorted(ELOs.keys(), key=lambda x: ELOs[x], reverse=True):
        elo = round(ELOs[name], ELO_DISPLAY_PRECISION)
        nb_combats = COUNT[name]
        nb_win = WINS[name]
        print(f"{name.ljust(max_length)} | {str(elo).ljust(7)} | {str(nb_combats).ljust(13)} | {nb_win}")

if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.abspath(__file__)))

    BRs: dict[str, dict[str, Any]] | dict[int, dict[str, Any]]
    if DATA_PATH:
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            BRs = json.load(f)
    else:
        start = int(input("ID de début : "))
        end = int(input("ID de fin : "))
        BRs = get_BRs_data(start, end)

    for br_data in BRs.values(): # L'ordre des combats influence les ELO.
        analyse_BR(br_data)

    print_scores("Général", Scores(ELOs=ELOs, COUNT=COUNT, WINS=WINS))
    for fight_type, title in FIGHT_TYPE_NAMES.items():
        print()
        print_scores(title, SCORES_BY_TYPE[fight_type])

    print()
    print(f'Nombre de trophées débloqués : {TOTAL_TROPHIES}')
    print(f'Nombre de coffres apparus : {TOTAL_CHESTS}')

    with open(RESULTS_OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump({"ELOs": ELOs, "COUNT": COUNT, "WINS": WINS,
                   "BY_TYPE": {str(fight_type): scores for fight_type, scores in SCORES_BY_TYPE.items()}},
                  f, indent=4, ensure_ascii=False)
