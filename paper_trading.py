"""Legacy completed-journal preservation without destructive schema migration."""

from pathlib import Path

import pandas as pd

from paper_simulator import PaperLedger


def load_legacy_journal(path):
    return pd.read_csv(Path(path))


def archive_legacy_journal(path, db_path):
    return PaperLedger(db_path).import_legacy_journal(path)
