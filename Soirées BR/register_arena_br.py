"""Requires an API key for each account, stored in the repository's keys.env.

Maintains arena registration for those accounts.
"""

from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep
from typing import Literal, TypedDict

import requests

API_BASE: str = "https://leekwars.com/api/arena"
REQUEST_TIMEOUT: float = 20.0
API_REQUEST_INTERVAL_SECONDS: float = 1.0
ArenaMode = Literal["Battle Royale", "War"]
# Valeurs envoyées par le sélecteur de mode du potager officiel.
PREFERENCE_BY_MODE: dict[ArenaMode, int] = {"Battle Royale": 0, "War": 1}
REQUESTED_MODE: ArenaMode = "Battle Royale"
LAST_API_REQUEST_COMPLETED_AT: float | None = None


class ArenaStatus(TypedDict):
    registered: bool


class ArenaRegistration(ArenaStatus):
    expires_in: int
    count: int
    countdown: int


@dataclass(frozen=True)
class Account:
    name: str
    leek_id: int
    session: requests.Session


def load_accounts() -> list[Account]:
    account_values: dict[str, list[str]] = {}
    env_path: Path = Path(__file__).resolve().parents[1] / "keys.env"

    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue

        name, value = line.split("=", maxsplit=1)
        name = name.strip()
        value = value.strip().strip("\"").strip("'")
        account_values.setdefault(name, []).append(value)

    accounts: list[Account] = []
    for name, values in account_values.items():
        api_key, leek_id = values
        accounts.append(
            Account(name=name, leek_id=int(leek_id), session=create_session(api_key))
        )
    return accounts


def create_session(api_key: str) -> requests.Session:
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {api_key}"
    return session


def wait_for_api_slot() -> None:
    if LAST_API_REQUEST_COMPLETED_AT is not None:
        delay: float = API_REQUEST_INTERVAL_SECONDS - (
            monotonic() - LAST_API_REQUEST_COMPLETED_AT
        )
        if delay > 0:
            sleep(delay)


def record_api_request() -> None:
    global LAST_API_REQUEST_COMPLETED_AT
    LAST_API_REQUEST_COMPLETED_AT = monotonic()


def maintain_registration(account: Account) -> None:
    wait_for_api_slot()
    status_response: requests.Response = account.session.get(
        f"{API_BASE}/get", timeout=REQUEST_TIMEOUT
    )
    record_api_request()
    status_response.raise_for_status()
    arena_status: ArenaStatus = status_response.json()
    if arena_status["registered"]:
        return

    wait_for_api_slot()
    registration_response: requests.Response = account.session.post(
        f"{API_BASE}/register",
        data={
            "leek_id": account.leek_id,
            "preference": PREFERENCE_BY_MODE[REQUESTED_MODE],
        },
        timeout=REQUEST_TIMEOUT,
    )
    record_api_request()
    registration_response.raise_for_status()
    registration: ArenaRegistration = registration_response.json()
    state: str = "inscrit" if registration["registered"] else "non inscrit"
    print(
        f"[{account.name}] poireau {account.leek_id} {state} pour {REQUESTED_MODE} "
        f"({registration['count']} inscrits, expiration dans {registration['expires_in']} s)."
    )


def main() -> None:
    accounts: list[Account] = load_accounts()
    print(
        f"Surveillance des inscriptions {REQUESTED_MODE} pour "
        f"{len(accounts)} compte(s). Ctrl+C pour arrêter."
    )

    while True:
        for account in accounts:
            maintain_registration(account)


if __name__ == "__main__":
    main()
