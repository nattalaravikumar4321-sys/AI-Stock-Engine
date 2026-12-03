"""Run explicitly on the user's PC; no import-time requests or secret output."""

from readiness import check_readiness

if __name__ == "__main__":
    print(check_readiness(live=True).to_string(index=False))
