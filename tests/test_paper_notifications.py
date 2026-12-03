from test_autopilot import CAL

from paper_notifications import database, deliver, enqueue, queue_events, queue_summary
from paper_trial import create_trial


def test_no_messages_without_opt_in_and_durable_duplicate_claim(tmp_path):
    class Bot:
        configured = True
        calls = []

        def send_text(self, message):
            self.calls.append(message)
            return {"status": "SENT"}

    b = Bot()
    enqueue("one", "PAPER test", tmp_path)
    enqueue("one", "duplicate", tmp_path)
    assert not deliver(False, b, tmp_path)
    assert deliver(True, b, tmp_path)[0]["status"] == "SENT"
    assert not deliver(True, b, tmp_path) and b.calls == ["PAPER test"]


def test_unknown_delivery_is_not_retried_and_explicit_rate_limit_is_delayed(tmp_path):
    class Bot:
        configured = True
        calls = 0

        def send_text(self, message):
            self.calls += 1
            return {"status": "UNKNOWN" if message == "unknown" else "RETRY_LATER"}

    b = Bot()
    enqueue("a", "unknown", tmp_path)
    enqueue("b", "rate", tmp_path)
    deliver(True, b, tmp_path, "2026-11-16 10:00+05:30")
    assert b.calls == 2
    assert not deliver(True, b, tmp_path, "2026-11-16 10:00:30+05:30")
    deliver(True, b, tmp_path, "2026-11-16 10:01+05:30")
    assert b.calls == 3


def test_paper_entry_exit_text_and_daily_summary_use_ledger_not_return_claims(tmp_path):
    from test_complete_research import NOW, valid_state
    from test_paper_trial import quotes

    from paper_simulator import PaperLedger
    from paper_trial import review, tick

    trial = tmp_path / "paper_trial"
    create_trial("2026-11-13", calendar=CAL, directory=trial, now=NOW)
    s = valid_state()
    tick(s, now=NOW, calendar=CAL, directory=trial, quotes=quotes(s))
    tick(
        s,
        now="2026-11-13 10:31+05:30",
        calendar=CAL,
        directory=trial,
        quotes=quotes(s, "2026-11-13 10:31+05:30"),
    )
    queue_events(trial, tmp_path)
    tick(
        s,
        now="2026-11-13 10:32+05:30",
        calendar=CAL,
        directory=trial,
        quotes=quotes(s, "2026-11-13 10:32+05:30", bid=7, ask=7.1),
    )
    queue_events(trial, tmp_path)
    report = review(trial, "2026-11-13 16:00+05:30")
    queue_summary(report, tmp_path)
    queue_summary(report, tmp_path)
    with database(tmp_path) as db:
        text = [r[0] for r in db.execute("SELECT text FROM outbox ORDER BY rowid")]
    assert len(text) == 3
    assert "PAPER FILLED" in text[0] and "Simulated fill" in text[0]
    assert "PAPER CLOSED" in text[1] and "Net realized" in text[1]
    assert "DAILY PAPER REVIEW" in text[2]
    pnl = PaperLedger(trial / "paper.sqlite3").performance()["net_realized_pnl"]
    assert f"{pnl:.2f}" in text[2] and pnl < 0
    assert all("No broker" in item for item in text)
