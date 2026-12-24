"""Scripted trading sessions with known answers."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tilt import CALM, CAUTION, TILT, Guard, RiskSettings, assess

T0 = 1_767_600_000.0  # fixed clock (a January 2026 morning, UTC)


class Session:
    """Builds an event stream like the exchange writes."""
    def __init__(self):
        self.events, self.next_id = [], 1

    def order(self, t, qty, side="Buy"):
        oid = self.next_id; self.next_id += 1
        self.events.append({"t": T0 + t, "type": "order", "id": oid, "qty": qty, "side": side})
        return oid

    def trade(self, t, qty, pnl):
        """An order that closes a position with the given realized P&L."""
        oid = self.order(t, qty)
        self.events.append({"t": T0 + t, "type": "fill", "id": oid, "qty": qty, "realized": pnl})
        return oid


def rules(report):
    return {a.rule for a in report.alerts}


def test_disciplined_trader_is_calm():
    s = Session()
    for i in range(6):
        s.trade(i * 300, 1, 50 if i % 2 else -40)
    r = assess(s.events, RiskSettings(), now=T0 + 1800)
    assert r.level == CALM and r.alerts == []


def test_loss_streak():
    s = Session()
    for i, pnl in enumerate([60, -30, -25, -40]):
        s.trade(i * 300, 1, pnl)
    r = assess(s.events, RiskSettings(), now=T0 + 1200)
    assert "loss_streak" in rules(r) and r.stats["loss_streak"] == 3


def test_revenge_entry_and_size_escalation_is_tilt():
    # Usual size 1; after a loss, a 3-lot order 12 seconds later.
    s = Session()
    for i in range(4):
        s.trade(i * 300, 1, 20)
    s.trade(1300, 1, -80)
    s.order(1312, 3)
    r = assess(s.events, RiskSettings(), now=T0 + 1313)
    assert {"revenge_entry", "size_escalation"} <= rules(r)
    assert r.score == 60 and r.level == TILT
    esc = next(a for a in r.alerts if a.rule == "size_escalation")
    assert esc.evidence == {"qty": 3, "usual_qty": 1}


def test_waiting_after_a_loss_is_not_revenge():
    s = Session()
    s.trade(0, 1, -50)
    s.order(120, 1)                      # 2 minutes later, normal size
    r = assess(s.events, RiskSettings(), now=T0 + 121)
    assert "revenge_entry" not in rules(r) and r.level == CALM


def test_daily_loss_warning_then_breach():
    s = Session()
    s.trade(0, 1, -420)                  # 84% of $500
    assert "daily_loss_warning" in rules(assess(s.events, RiskSettings(), now=T0 + 10))
    s.trade(600, 1, -100)                # -520 total
    r = assess(s.events, RiskSettings(), now=T0 + 610)
    assert "daily_loss_limit" in rules(r) and r.level == TILT


def test_yesterdays_losses_do_not_count():
    s = Session()
    s.trade(0, 1, -450)
    r = assess(s.events, RiskSettings(), now=T0 + 86_400 * 2)
    assert r.stats["day_pnl"] == 0 and "daily_loss_warning" not in rules(r)


def test_overtrading():
    s = Session()
    for i in range(12):
        s.order(i * 20, 1)
    r = assess(s.events, RiskSettings(), now=T0 + 240)
    assert "overtrading" in rules(r) and r.level == CAUTION


def test_multi_fill_order_counts_as_one_trade():
    s = Session()
    oid = s.order(0, 2)
    s.events.append({"t": T0, "type": "fill", "id": oid, "qty": 1, "realized": -10})
    s.events.append({"t": T0 + 1, "type": "fill", "id": oid, "qty": 1, "realized": -15})
    r = assess(s.events, RiskSettings(), now=T0 + 2)
    assert r.stats["closed_trades"] == 1 and r.stats["day_pnl"] == -25


def test_cooldown_is_opt_in():
    s = Session()
    s.trade(0, 1, -600)
    report = assess(s.events, RiskSettings(), now=T0 + 1)
    g = Guard()
    g.update(7, report, now=T0 + 1)
    assert g.blocked_for(7, now=T0 + 2) == 0          # not enabled: never blocks
    g.for_trader(7).cooldown_enabled = True
    g.update(7, report, now=T0 + 1)
    assert g.blocked_for(7, now=T0 + 61) == 540       # 10 min cooldown, 1 min elapsed
    assert g.blocked_for(7, now=T0 + 700) == 0
