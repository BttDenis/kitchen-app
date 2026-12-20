"""Разнести «Прочее» по категориям по правилам и заморозить остатки в «Заморозке».

sudo -u kitchen KITCHEN_DB=/home/kitchen/data/kitchen.db /home/kitchen/app/venv/bin/python -m scripts.recategorize
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, domain  # noqa: E402

if __name__ == "__main__":
    db.migrate()
    with db.transaction() as conn:
        print(json.dumps(domain.recategorize(conn, all_products='--all' in sys.argv), ensure_ascii=False, indent=1))
