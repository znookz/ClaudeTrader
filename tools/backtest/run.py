"""実行: python -m tools.backtest.run <strategy> <SYMBOL> [--holdout]"""
import argparse
import json
import sys

from .protocol import evaluate


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="strategy のバックテスト")
    parser.add_argument("strategy")
    parser.add_argument("symbol")
    parser.add_argument("--holdout", action="store_true", help="holdout を 1 回だけ見る（実行履歴が残る）")
    args = parser.parse_args(argv)

    path = evaluate(args.strategy, args.symbol, args.holdout)
    report = json.loads(path.read_text(encoding="utf-8"))
    print(json.dumps({"report": str(path), "in_sample": report["in_sample"], "verdict": report["verdict"]}, indent=2))
    return 0 if report["verdict"]["status"] != "FAIL" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
