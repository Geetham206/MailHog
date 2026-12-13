"""python -m evals.run --suite <classification|gathering|bug|prd|conflict|safety|all> --repeat N"""

from evals.runner.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
