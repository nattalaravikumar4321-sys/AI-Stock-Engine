"""Compatibility command for independent read-only diagnostics."""

from readiness import check_readiness

if __name__ == "__main__":
    print(check_readiness(live=True).to_string(index=False))
