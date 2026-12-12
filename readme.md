# Gangster Empire / La Cosa Nostra – OpenSpiel simulator

A 3–5 player card game built on [OpenSpiel](https://github.com/google-deepmind/open_spiel), with an operator GUI for logging real games.
Game content (cards, numbers, turn flow) is data; game logic is small registered Python functions.

## Quick start

```bash
pip install open_spiel
python game.py        # random self-play for 3, 4 and 5 players
python gui.py         # operator GUI at http://127.0.0.1:8000 (or: python gui.py 8765)
```

## Files

| File | Purpose |
|---|---|
| `content.json` | **Active game definition**: rules numbers, scoring weights, turn flow, phases, and the cards the engine currently uses. |
| `cards.json` | **Full La Cosa Nostra deck** (90 card entries, uniform header). Data only, see [Status](#status). |
| `rules.py` | Game logic: actions, automatic phases, card effects, scoring. Add new mechanics here. |
| `game.py` | OpenSpiel `Game` / `State`, phase engine, live-game card feed. Rarely needs editing. |
| `gui.py` | Local web server (stdlib only): session handling, undo, replay, JSON API. |
| `gui.html` | Operator UI: game tab (log turns) and content tab (edit cards/rules/flow). |
| `session.json` | Auto-created. The running live game (content snapshot, players, log). Delete to reset. |

## How the pieces fit

```
content.json ──► Config (game.py) ──► GangsterGame / GangsterState ◄── rules.py (ACTIONS, AUTO, EFFECTS)
                                              ▲
                                  gui.py (replays session.json) ◄── gui.html
```

### `content.json` – rules, flow, cards

```json
"flow": ["action", "refill_market"],
"phases": {
  "action": {"repeat": 1, "actions": ["collect", "hire", "buy", "pass"]},
  "refill_market": {"auto": "refill_market"}
}
```
- `flow` is the order of phases within one player's turn. Reorder or add phases freely.
- A phase with `actions` is a decision (the player picks one; `repeat` = how many times). A phase with `auto` runs a function without input.
- Unknown phase, action or effect names fail at load time with a clear message.

Cards are grouped by deck; `count` is the number of physical copies:

```json
"order": [{"name": "Extortion", "count": 6, "target": "other",
           "effect": {"type": "steal", "per_gangster": 2}}]
```

### `rules.py` – adding logic

```python
@effect("gain_money")                       # card effect: {"effect": {"type": "gain_money", "amount": 4}}
def _gain(s, p, target, amount):
    s.players[p].money += amount

@auto("refill_market")                      # automatic phase, used in "phases"
def _refill(s, p): ...

@action                                     # player decision, used in a phase's "actions"
class Hire(Action):
    name = "hire"
    def legal(self, s, p, arg): return s.players[p].money >= s.cfg.rules["hire_cost"]
    def apply(self, s, p, arg): ...
```
- `Action.args(cfg)` lists every possible argument (e.g. market slot 0–3) so OpenSpiel gets a fixed action table.
- `s` is the game state: `s.players`, `s.market`, `s.decks`, `s.cfg.rules`, and `s.draw(deck)` to draw a card.
- Scoring is `rules["score_weights"]` applied to `laundered`, `influence`, `money`, `businesses` (see `metrics()`).

### `game.py` – engine

- `Config`: immutable definition built from the content; builds the action table and validates names.
- `GangsterState._run()`: advances through `flow` until a player decision is needed, or the game ends.
- Players have `PUBLIC` and `PRIVATE` field tuples; `observation_string(p)` shows all public fields plus `p`'s private ones.
- Two modes:

```python
game.new_initial_state()                                   # simulation: decks shuffled
game.new_initial_state(feed=["Bank", "Bar"], names=[...])  # live: draws come from the operator
```
In live mode, a draw with no supplied card raises `NeedCard(deck, options)`; the GUI asks the operator which physical card appeared and retries.

### `gui.py` / `gui.html` – operator tool

| Endpoint | Body | Result |
|---|---|---|
| `GET /api/state` | – | current snapshot + log |
| `POST /api/new` | `{"names": [...], "draws": [...]}` | start a live game |
| `POST /api/act` | `{"action": id, "draws": [...]}` | log a real turn |
| `POST /api/undo` | `{}` | remove last turn (state is rebuilt by replay) |
| `GET/POST /api/content` | content JSON | read / validate-and-save `content.json` |

A response `{"need": "business", "options": [...]}` means "which card was drawn?"; resend the same request with the card name appended to `draws`.
The game is saved to `session.json` after every step and resumes on restart. The GUI shows all private fields, so it is for the operator only.

### `cards.json` – full deck

Every card has the same header; unused fields are `null` / `[]`:

```json
{
  "id": "job.r3_27_drogenlabor", "deck": "job", "kind": "money", "name": "Drogenlabor",
  "count": 1, "count_by_round": null, "round": 3, "family": null, "strength": null,
  "price": null, "income": null, "timing": "planned", "target": "none",
  "requires": [{"card": "Werkstatt", "qty": 1}, {"card": "Drogendealer", "qty": 1}],
  "levels": [{"reward": 10000, "min_die": 3}, {"reward": 14000, "min_die": null}],
  "effect": null, "text": null
}
```
Decks: `business`, `gangster`, `boss`, `monopoly`, `action`, `influence`, `job`. The `meta` block lists totals and known gaps.

## Status

- `content.json` currently runs a **simplified placeholder game** (money, gangsters, businesses, laundering, orders). Dice, jobs, bosses and monopolies are not implemented yet.
- `cards.json` is **not read by the engine yet**. To use it, group it by deck and implement what it references:

```python
import json
from collections import defaultdict

def load_cards(path="cards.json"):
    by_deck = defaultdict(list)
    for c in json.load(open(path, encoding="utf-8"))["cards"]:
        by_deck[c["deck"]].append(c)
    return dict(by_deck)
```
  Before it can replace `content.json`'s `cards`:
  1. Fill the `null` business counts and gangster strength (see `meta.gaps`); the engine treats `count` as a number.
  2. Implement an `@effect` for each `effect.type` used (`kill`, `deactivate`, `launder`, ...); unknown types are rejected at load.
  3. Add the missing mechanics in `rules.py` (dice rolls vs. `min_die`, job resolution using `requires` and `levels`, reactions with `timing: "reaction"`).