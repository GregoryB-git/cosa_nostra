"""OpenSpiel game. The turn flow, actions and cards come from content.json; logic lives in rules.py."""
import json
import os
import random

import pyspiel
from rules import ACTIONS, AUTO, EFFECTS, score, setup

MIN_PLAYERS, MAX_PLAYERS = 3, 5
CONTENT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "content.json")

_GAME_TYPE = pyspiel.GameType(
    short_name="gangster_empire", long_name="Gangster Empire",
    dynamics=pyspiel.GameType.Dynamics.SEQUENTIAL,
    chance_mode=pyspiel.GameType.ChanceMode.DETERMINISTIC,
    information=pyspiel.GameType.Information.IMPERFECT_INFORMATION,
    utility=pyspiel.GameType.Utility.ZERO_SUM,
    reward_model=pyspiel.GameType.RewardModel.TERMINAL,
    max_num_players=MAX_PLAYERS, min_num_players=MIN_PLAYERS,
    provides_information_state_string=True, provides_information_state_tensor=False,
    provides_observation_string=True, provides_observation_tensor=False,
    parameter_specification={"players": 3, "seed": 0})


def load_content(path=CONTENT):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class NeedCard(Exception):
    """Live mode: the engine needs to know which physical card was drawn."""
    def __init__(self, deck, options):
        super().__init__(deck)
        self.deck, self.options = deck, options


class Config:
    """Immutable game definition (content + player count) shared by all states."""
    def __init__(self, content, n):
        self.rules, self.cards, self.flow, self.phases = (
            content["rules"], content["cards"], content["flow"], content["phases"])
        self.n = n
        self._validate()
        self.actions, self.phase_actions, index = [], {}, {}
        for ph, cfg in self.phases.items():
            ids = []
            for name in cfg.get("actions", []):
                for arg in ACTIONS[name].args(self):
                    if (name, arg) not in index:
                        index[(name, arg)] = len(self.actions)
                        self.actions.append((name, arg))
                    ids.append(index[(name, arg)])
            self.phase_actions[ph] = ids

    def _validate(self):
        for ph in self.flow:
            if ph not in self.phases:
                raise ValueError(f"flow phase '{ph}' is not defined in phases")
            cfg = self.phases[ph]
            if "auto" in cfg and cfg["auto"] not in AUTO:
                raise ValueError(f"unknown auto phase '{cfg['auto']}'")
            for a in cfg.get("actions", []):
                if a not in ACTIONS:
                    raise ValueError(f"unknown action '{a}'")
        if all("auto" in self.phases[p] for p in self.flow):
            raise ValueError("flow needs at least one decision phase")
        for deck, cards in self.cards.items():
            for c in cards:
                if c.get("effect") and c["effect"].get("type") not in EFFECTS:
                    raise ValueError(f"card '{c['name']}': unknown effect {c['effect']}")

    def __deepcopy__(self, memo):
        return self


class Player:
    PUBLIC = ("name", "money", "gangsters", "businesses")
    PRIVATE = ("laundered", "orders", "influence", "chips")

    def __init__(self, name, rules):
        self.name, self.money, self.gangsters = name, rules["start_money"], rules["start_gangsters"]
        self.businesses, self.orders, self.influence = [], [], []
        self.laundered = self.chips = 0

    def fields(self, keys):
        return {k: _fmt(getattr(self, k)) for k in keys}


def _fmt(v):
    return [c["name"] for c in v] if isinstance(v, list) else v


class GangsterGame(pyspiel.Game):
    def __init__(self, params=None, content=None):
        params = params or {}
        self.rng = random.Random(params.get("seed", 0))
        self.cfg = Config(content or load_content(), params.get("players", 3))
        c = self.cfg
        turns = sum(c.phases[p].get("repeat", 1) for p in c.flow if "auto" not in c.phases[p])
        super().__init__(
            _GAME_TYPE,
            pyspiel.GameInfo(num_distinct_actions=len(c.actions), max_chance_outcomes=0,
                             num_players=c.n, min_utility=-1.0, max_utility=1.0, utility_sum=0.0,
                             max_game_length=c.rules["max_rounds"] * c.n * turns),
            params)

    def new_initial_state(self, feed=None, names=None):
        """feed=None: simulation (shuffled decks). feed=[card names]: live game where the operator
        reports each physical card drawn (see NeedCard)."""
        return GangsterState(self, feed, names)


class GangsterState(pyspiel.State):
    def __init__(self, game, feed=None, names=None):
        super().__init__(game)
        c = self.cfg = game.cfg
        self.feed = None if feed is None else list(feed)
        self.decks = {d: [dict(card) for card in cards for _ in range(card.get("count", 1))]
                      for d, cards in c.cards.items()}
        if self.feed is None:
            for deck in self.decks.values():
                game.rng.shuffle(deck)
        self.players = [Player(names[i] if names else f"P{i}", c.rules) for i in range(c.n)]
        self.market = [None] * c.rules["market_size"]
        self.turn = self.cur = self.phase_idx = self.phase_uses = 0
        self.done = False
        setup(self)
        self._run()

    # ----- helpers used by rules.py -----
    def draw(self, deck):
        pool = self.decks[deck]
        if not pool:
            return None
        if self.feed is None:
            return pool.pop()
        if not self.feed:
            raise NeedCard(deck, sorted({c["name"] for c in pool}))
        name = self.feed.pop(0)
        i = next((k for k, c in enumerate(pool) if c["name"] == name), None)
        if i is None:
            raise ValueError(f"'{name}' is not left in the {deck} deck")
        return pool.pop(i)

    def end_phase(self):
        self.phase_uses = 10 ** 9

    # ----- phase engine -----
    def _phase_ids(self):
        ph = self.cfg.flow[self.phase_idx]
        return [i for i in self.cfg.phase_actions[ph]
                if ACTIONS[self.cfg.actions[i][0]].legal(self, self.cur, self.cfg.actions[i][1])]

    def _run(self):
        c = self.cfg
        while not self.done:
            if self.phase_idx >= len(c.flow):
                self.turn += 1
                self.cur, self.phase_idx, self.phase_uses = self.turn % c.n, 0, 0
                if self.cur == 0 and (self.turn >= c.rules["max_rounds"] * c.n or
                                      any(p.laundered >= c.rules["laundered_target"] for p in self.players)):
                    self.done = True
                continue
            cfg = c.phases[c.flow[self.phase_idx]]
            if "auto" in cfg:
                AUTO[cfg["auto"]](self, self.cur)
            elif self.phase_uses < cfg.get("repeat", 1) and self._phase_ids():
                return
            self.phase_idx += 1
            self.phase_uses = 0

    # ----- OpenSpiel API -----
    def current_player(self):
        return pyspiel.PlayerId.TERMINAL if self.done else self.cur

    def is_terminal(self):
        return self.done

    def _legal_actions(self, player):
        return self._phase_ids()

    def _apply_action(self, a):
        name, arg = self.cfg.actions[a]
        ACTIONS[name].apply(self, self.cur, arg)
        self.phase_uses += 1
        self._run()

    def _action_to_string(self, player, a):
        name, arg = self.cfg.actions[a]
        return ACTIONS[name].label(arg, self)

    def returns(self):
        n = self.cfg.n
        if not self.done:
            return [0.0] * n
        scores = [score(self, i) for i in range(n)]
        win = [i for i, s in enumerate(scores) if s == max(scores)]
        if len(win) == n:
            return [0.0] * n
        return [1.0 / len(win) if i in win else -1.0 / (n - len(win)) for i in range(n)]

    def observation_string(self, player):
        """Public fields of everyone + private fields of `player` only."""
        show = lambda pl, keys: " ".join(f"{k}={v}" for k, v in pl.fields(keys).items())
        shared = f"market={[c and c['name'] for c in self.market]} " + \
                 " ".join(f"{d}_deck={len(v)}" for d, v in self.decks.items())
        return (" | ".join(show(p, Player.PUBLIC) for p in self.players) + "\n" + shared +
                "\nprivate: " + show(self.players[player], Player.PRIVATE))

    def information_state_string(self, player):
        return self.observation_string(player)

    def __str__(self):
        return "\n".join(self.observation_string(i) for i in range(self.cfg.n))

    def snapshot(self):
        """Full (operator) view as JSON-friendly dict."""
        c = self.cfg
        keys = Player.PUBLIC + Player.PRIVATE
        s = {"columns": list(keys) + ["score"], "done": self.done,
             "players": [{**p.fields(keys), "score": score(self, i)} for i, p in enumerate(self.players)],
             "market": [x and x["name"] for x in self.market],
             "decks": {d: {n: sum(1 for x in v if x["name"] == n) for n in sorted({x["name"] for x in v})}
                       for d, v in self.decks.items()}}
        if self.done:
            s["returns"] = self.returns()
        else:
            s.update(current=self.cur, round=self.turn // c.n + 1, phase=c.flow[self.phase_idx],
                     legal=[{"id": i, "label": self._action_to_string(self.cur, i)} for i in self.legal_actions()])
        return s


pyspiel.register_game(_GAME_TYPE, GangsterGame)

if __name__ == "__main__":
    for n in range(MIN_PLAYERS, MAX_PLAYERS + 1):
        game = pyspiel.load_game("gangster_empire", {"players": n, "seed": n})
        s = game.new_initial_state()
        while not s.is_terminal():
            s.apply_action(random.choice(s.legal_actions()))
        print(f"{n} players, turns={s.turn}, scores={[score(s, i) for i in range(n)]}, returns={s.returns()}")
    print(s.observation_string(0))