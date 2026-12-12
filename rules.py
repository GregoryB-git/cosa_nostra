"""Game logic building blocks.

To add content/logic, register it here and reference its name from content.json:
  @effect("name")  - card effect, referenced as {"effect": {"type": "name", ...params}}
  @auto("name")    - automatic phase, referenced as {"auto": "name"} in "phases"
  @action          - player decision, listed in a phase's "actions"
"""
ACTIONS, AUTO, EFFECTS = {}, {}, {}


def effect(name):
    def deco(f):
        EFFECTS[name] = f
        return f
    return deco


def auto(name):
    def deco(f):
        AUTO[name] = f
        return f
    return deco


def action(cls):
    ACTIONS[cls.name] = cls()
    return cls


class Action:
    name = ""

    def args(self, cfg): return [None]          # all possible arguments (fixed per game)
    def legal(self, s, p, arg): return True
    def apply(self, s, p, arg): pass
    def label(self, arg, s): return self.name


# ---------- helpers ----------
def income(s, p):
    pl = s.players[p]
    return sum(b.get("income", 0) for b in pl.businesses) + s.cfg.rules["gangster_income"] * pl.gangsters


def metrics(pl):
    return {"laundered": pl.laundered, "influence": sum(c.get("points", 0) for c in pl.influence),
            "money": pl.money, "businesses": len(pl.businesses)}


def score(s, p):
    m = metrics(s.players[p])
    return sum(w * m[k] for k, w in s.cfg.rules["score_weights"].items())


def run_effect(s, p, card, target):
    e = card.get("effect")
    if e:
        EFFECTS[e["type"]](s, p, target, **{k: v for k, v in e.items() if k != "type"})


def setup(s):
    """Initial deal: fill the market, give starting order cards."""
    AUTO["refill_market"](s, 0)
    for pl in s.players:
        for _ in range(s.cfg.rules["start_orders"]):
            c = s.draw("order")
            if c:
                pl.orders.append(c)


# ---------- effects ----------
@effect("gain_money")
def _gain(s, p, target, amount):
    s.players[p].money += amount


@effect("steal")
def _steal(s, p, target, amount=0, per_gangster=0):
    me, t = s.players[p], s.players[target]
    n = min(t.money, amount + per_gangster * me.gangsters)
    t.money -= n
    me.money += n


@effect("lose_gangsters")
def _lose(s, p, target, amount=1):
    t = s.players[target]
    t.gangsters = max(0, t.gangsters - amount)


# ---------- automatic phases ----------
@auto("refill_market")
def _refill(s, p):
    for i, c in enumerate(s.market):
        if c is None:
            s.market[i] = s.draw("business")


# ---------- actions ----------
@action
class Pass(Action):
    name = "pass"
    def apply(self, s, p, arg): s.end_phase()


@action
class Collect(Action):
    name = "collect"
    def apply(self, s, p, arg): s.players[p].money += income(s, p)


@action
class Hire(Action):
    name = "hire"
    def legal(self, s, p, arg): return s.players[p].money >= s.cfg.rules["hire_cost"]
    def apply(self, s, p, arg):
        s.players[p].money -= s.cfg.rules["hire_cost"]
        s.players[p].gangsters += 1


@action
class Buy(Action):
    name = "buy"
    def args(self, cfg): return list(range(cfg.rules["market_size"]))
    def legal(self, s, p, i): return s.market[i] is not None and s.players[p].money >= s.market[i]["price"]
    def apply(self, s, p, i):
        card, s.market[i] = s.market[i], None
        s.players[p].money -= card["price"]
        s.players[p].businesses.append(card)
        run_effect(s, p, card, p)
    def label(self, i, s): return f"buy {s.market[i]['name'] if s.market[i] else '-'} (slot {i})"


@action
class Launder(Action):
    name = "launder"
    def legal(self, s, p, arg): return s.players[p].money > 0
    def apply(self, s, p, arg):
        pl = s.players[p]
        n = min(pl.money, s.cfg.rules["launder_amount"])
        pl.money -= n
        pl.laundered += n
        pl.chips += s.cfg.rules["chips_per_launder"]


@action
class DrawInfluence(Action):
    name = "draw_influence"
    def legal(self, s, p, arg): return s.players[p].money >= s.cfg.rules["draw_cost"] and bool(s.decks["influence"])
    def apply(self, s, p, arg):
        s.players[p].money -= s.cfg.rules["draw_cost"]
        card = s.draw("influence")
        s.players[p].influence.append(card)
        run_effect(s, p, card, p)


@action
class ChipOrder(Action):
    name = "chip_order"
    def legal(self, s, p, arg): return s.players[p].chips > 0 and bool(s.decks["order"])
    def apply(self, s, p, arg):
        s.players[p].chips -= 1
        s.players[p].orders.append(s.draw("order"))
    def label(self, arg, s): return "spend chip: draw order"


@action
class Order(Action):
    name = "order"
    def args(self, cfg):
        return [(n, t) for n in sorted({c["name"] for c in cfg.cards["order"]}) for t in range(cfg.n)]

    @staticmethod
    def kind(s, name): return next(c for c in s.cfg.cards["order"] if c["name"] == name).get("target", "other")

    def legal(self, s, p, arg):
        name, t = arg
        if not any(c["name"] == name for c in s.players[p].orders):
            return False
        return t != p if self.kind(s, name) == "other" else t == 0

    def apply(self, s, p, arg):
        name, t = arg
        orders = s.players[p].orders
        card = orders.pop(next(i for i, c in enumerate(orders) if c["name"] == name))
        run_effect(s, p, card, t if self.kind(s, name) == "other" else p)

    def label(self, arg, s):
        name, t = arg
        return f"play {name}" + (f" on {s.players[t].name}" if self.kind(s, name) == "other" else "")