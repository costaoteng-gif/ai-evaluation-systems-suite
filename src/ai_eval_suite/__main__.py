"""Allow invoking the CLI via ``python -m ai_eval_suite``."""

from ai_eval_suite.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
