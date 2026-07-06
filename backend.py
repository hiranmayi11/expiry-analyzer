from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from flask import Flask, jsonify
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

@app.route("/test")
def test():
    return jsonify({"message": "Backend working"})
@app.route("/items")
def get_items():
    sample_items = [
        {
            "name": "bread",
            "storage": "pantry",
            "purchase_date": "2026-04-20",
            "cost": 40,
            "used": False,
        },
        {
            "name": "milk",
            "storage": "fridge",
            "purchase_date": "2026-04-25",
            "cost": 65,
            "used": False,
        },
    ]

    updated_items = refresh_item_statuses(sample_items)
    return jsonify(updated_items)


DATASET_PATH = Path(__file__).parent / "data" / "food_shelf_life_dataset.csv"

DATE_PATTERNS = (
    re.compile(r"\b(\d{2})[/-](\d{2})[/-](\d{2,4})\b"),
    re.compile(r"\b(\d{4})[/-](\d{2})[/-](\d{2})\b"),
)

RECEIPT_NOISE_PATTERNS = (
    re.compile(r"\bgst\b", re.IGNORECASE),
    re.compile(r"\btax\b", re.IGNORECASE),
    re.compile(r"\btotal\b", re.IGNORECASE),
    re.compile(r"\bsubtotal\b", re.IGNORECASE),
    re.compile(r"\bdiscount\b", re.IGNORECASE),
    re.compile(r"\bround(?:ed)?\b", re.IGNORECASE),
    re.compile(r"\bbalance\b", re.IGNORECASE),
    re.compile(r"\bchange\b", re.IGNORECASE),
    re.compile(r"\bcash\b", re.IGNORECASE),
    re.compile(r"\bupi\b", re.IGNORECASE),
    re.compile(r"\bcard\b", re.IGNORECASE),
    re.compile(r"\bvisa\b", re.IGNORECASE),
    re.compile(r"\bmastercard\b", re.IGNORECASE),
    re.compile(r"\binvoice\b", re.IGNORECASE),
    re.compile(r"\bbill\s*no\b", re.IGNORECASE),
    re.compile(r"\bphone\b", re.IGNORECASE),
    re.compile(r"\bmobile\b", re.IGNORECASE),
    re.compile(r"\baddress\b", re.IGNORECASE),
    re.compile(r"\bthank\b", re.IGNORECASE),
    re.compile(r"\bitems?\b", re.IGNORECASE),
)

UNIT_PATTERN = r"(?:pcs?|pc|kg|g|gm|gms|l|lt|ltr|litre|litres|ml|pack|packs|box|boxes|doz|dozen)"


@dataclass(frozen=True)
class ShelfLifeRule:
    keyword: str
    category: str
    storage: str
    shelf_life_days: int
    notes: str = ""


def load_shelf_life_rules(dataset_path: Path = DATASET_PATH) -> Dict[tuple[str, str], ShelfLifeRule]:
    rules: Dict[tuple[str, str], ShelfLifeRule] = {}

    with dataset_path.open("r", encoding="utf-8", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        for row in reader:
            keyword = row["keyword"].strip().lower()
            storage = row["storage"].strip().lower()
            rules[(keyword, storage)] = ShelfLifeRule(
                keyword=keyword,
                category=row["category"].strip(),
                storage=storage,
                shelf_life_days=int(row["shelf_life_days"]),
                notes=row.get("notes", "").strip(),
            )

    return rules


def get_shelf_life_days(
    item_name: str,
    storage: str,
    rules: Dict[tuple[str, str], ShelfLifeRule],
) -> Optional[int]:
    normalized_name = item_name.strip().lower()
    normalized_storage = storage.strip().lower()

    direct_match = rules.get((normalized_name, normalized_storage))
    if direct_match:
        return direct_match.shelf_life_days

    for (keyword, rule_storage), rule in rules.items():
        if rule_storage == normalized_storage and keyword in normalized_name:
            return rule.shelf_life_days

    return None


def derive_expiry_date(
    item: Dict[str, Any],
    rules: Dict[tuple[str, str], ShelfLifeRule],
) -> Optional[str]:
    if item.get("expiry_date"):
        return str(item["expiry_date"])

    purchase_date = item.get("purchase_date")
    storage = item.get("storage")
    name = item.get("name") or item.get("item_name")

    if not purchase_date or not storage or not name:
        return None

    shelf_life_days = get_shelf_life_days(str(name), str(storage), rules)
    if shelf_life_days is None:
        return None

    purchase = datetime.strptime(str(purchase_date), "%Y-%m-%d")
    expiry = purchase + timedelta(days=shelf_life_days)
    return expiry.strftime("%Y-%m-%d")


def refresh_item_statuses(
    items: Iterable[Dict[str, Any]],
    collection: Any = None,
    dataset_path: Path = DATASET_PATH,
) -> List[Dict[str, Any]]:
    rules = load_shelf_life_rules(dataset_path)
    today = datetime.today()
    refreshed_items: List[Dict[str, Any]] = []

    for item in items:
        expiry_date = derive_expiry_date(item, rules)
        if expiry_date:
            item["expiry_date"] = expiry_date

        if not item.get("expiry_date"):
            item["status"] = "unknown"
            refreshed_items.append(item)
            continue

        expiry = datetime.strptime(str(item["expiry_date"]), "%Y-%m-%d")

        if item.get("used"):
            status = "used"
        elif today > expiry:
            status = "expired"
        elif (expiry - today).days <= 2:
            status = "near_expiry"
        else:
            status = "active"

        item["status"] = status

        if collection is not None and item.get("_id") is not None:
            collection.update_one(
                {"_id": item["_id"]},
                {"$set": {"status": status, "expiry_date": item.get("expiry_date")}},
            )

        refreshed_items.append(item)

    return refreshed_items


def calculate_total_loss(items: Iterable[Dict[str, Any]]) -> float:
    total_loss = 0.0

    for item in items:
        if item.get("status") == "expired" and not item.get("used"):
            total_loss += float(item.get("cost", item.get("price", 0)) or 0)

    return total_loss


def parse_iso_date(date_value: Any) -> Optional[datetime]:
    if not date_value:
        return None

    try:
        return datetime.strptime(str(date_value), "%Y-%m-%d")
    except ValueError:
        return None


def determine_expiry_state(
    item: Dict[str, Any],
    reference_date: Optional[datetime] = None,
) -> Dict[str, Any]:
    today = reference_date or datetime.today()
    today = today.replace(hour=0, minute=0, second=0, microsecond=0)

    expiry = parse_iso_date(item.get("expiry_date") or item.get("expiryDate"))
    used = bool(item.get("used"))

    if used:
        return {
            "status": "used",
            "overdue_days": 0,
            "days_left": None,
            "alert_type": None,
            "alert_message": "",
        }

    if expiry is None:
        return {
            "status": "unknown",
            "overdue_days": 0,
            "days_left": None,
            "alert_type": None,
            "alert_message": "",
        }

    expiry = expiry.replace(hour=0, minute=0, second=0, microsecond=0)
    day_diff = (expiry - today).days
    item_name = str(item.get("name") or item.get("item_name") or "This item").strip() or "This item"

    if day_diff < 0:
        return {
            "status": "Expired",
            "overdue_days": abs(day_diff),
            "days_left": day_diff,
            "alert_type": "expired",
            "alert_message": f"{item_name} has expired!",
        }

    if day_diff <= 2:
        if day_diff == 0:
            message = f"{item_name} expires today!"
        else:
            day_label = "day" if day_diff == 1 else "days"
            message = f"{item_name} is about to expire in {day_diff} {day_label}!"

        return {
            "status": "Expiring",
            "overdue_days": 0,
            "days_left": day_diff,
            "alert_type": "near_expiry",
            "alert_message": message,
        }

    return {
        "status": "Fresh",
        "overdue_days": 0,
        "days_left": day_diff,
        "alert_type": None,
        "alert_message": "",
    }


def build_expiry_alerts(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    alerts: List[Dict[str, Any]] = []

    for item in items:
        state = determine_expiry_state(item)
        if not state["alert_type"]:
            continue

        alerts.append(
            {
                "item_id": str(item.get("_id") or item.get("id") or ""),
                "name": str(item.get("name") or item.get("item_name") or "Unnamed item"),
                "expiry_date": str(item.get("expiry_date") or item.get("expiryDate") or ""),
                "status": state["status"],
                "days_left": state["days_left"],
                "message": state["alert_message"],
            }
        )

    return alerts


def normalize_receipt_date(raw_date: str) -> Optional[str]:
    cleaned = raw_date.strip()

    for pattern in DATE_PATTERNS:
        match = pattern.search(cleaned)
        if not match:
            continue

        groups = match.groups()
        try:
            if len(groups[0]) == 4:
                year, month, day = int(groups[0]), int(groups[1]), int(groups[2])
            else:
                day, month = int(groups[0]), int(groups[1])
                year = int(groups[2])
                if year < 100:
                    year += 2000 if year < 70 else 1900

            parsed = datetime(year, month, day)
            return parsed.strftime("%d-%m-%Y")
        except ValueError:
            continue

    return None


def extract_receipt_date(ocr_text: str) -> str:
    for line in ocr_text.splitlines():
        normalized = normalize_receipt_date(line)
        if normalized:
            return normalized

    for pattern in DATE_PATTERNS:
        match = pattern.search(ocr_text)
        if match:
            normalized = normalize_receipt_date(match.group(0))
            if normalized:
                return normalized

    return ""


def is_noise_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True

    lowered = stripped.lower()
    if len(stripped) < 3:
        return True

    if re.fullmatch(r"[\d\s:./-]+", stripped):
        return True

    if any(pattern.search(lowered) for pattern in RECEIPT_NOISE_PATTERNS):
        return True

    return False


def extract_amount(line: str) -> Optional[float]:
    amount_matches = re.findall(r"(?:rs\.?\s*)?(\d{1,5}(?:[.,]\d{1,2})?)", line, flags=re.IGNORECASE)

    if not amount_matches:
        return None

    for candidate in reversed(amount_matches):
        normalized = candidate.replace(",", ".")
        try:
            amount = float(normalized)
        except ValueError:
            continue

        if amount > 0:
            return amount

    return None


def extract_quantity(line: str) -> float:
    quantity_patterns = (
        re.compile(r"\bqty\s*[:x-]?\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE),
        re.compile(r"\bx\s*(\d+(?:\.\d+)?)\b", re.IGNORECASE),
        re.compile(r"\b(\d+(?:\.\d+)?)\s*x\b", re.IGNORECASE),
        re.compile(rf"\b(\d+(?:\.\d+)?)\s*{UNIT_PATTERN}\b", re.IGNORECASE),
    )

    for pattern in quantity_patterns:
        match = pattern.search(line)
        if not match:
            continue

        try:
            return float(match.group(1))
        except ValueError:
            continue

    return 1.0


def clean_item_name(line: str, amount: Optional[float], quantity: float) -> str:
    cleaned = re.sub(r"\bqty\s*[:x-]?\s*\d+(?:\.\d+)?\b", " ", line, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bx\s*\d+(?:\.\d+)?\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b\d+(?:\.\d+)?\s*x\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(rf"\b\d+(?:\.\d+)?\s*{UNIT_PATTERN}\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:rs\.?|inr)\b", " ", cleaned, flags=re.IGNORECASE)

    if amount is not None:
        amount_patterns = {
            f"{amount:.2f}",
            f"{amount:.1f}",
            f"{int(amount)}" if amount.is_integer() else "",
        }
        for pattern in amount_patterns:
            if pattern:
                cleaned = re.sub(rf"(?<!\d){re.escape(pattern)}(?!\d)", " ", cleaned)

    if quantity != 1:
        quantity_patterns = {
            f"{quantity:.2f}",
            f"{quantity:.1f}",
            f"{int(quantity)}" if float(quantity).is_integer() else "",
        }
        for pattern in quantity_patterns:
            if pattern:
                cleaned = re.sub(rf"(?<!\d){re.escape(pattern)}(?!\d)", " ", cleaned)

    cleaned = re.sub(r"[^A-Za-z0-9&()'./+\-\s]", " ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" -:.")
    return cleaned.title()


def parse_receipt_ocr_text(ocr_text: str) -> Dict[str, Any]:
    date = extract_receipt_date(ocr_text)
    parsed_items: List[Dict[str, Any]] = []

    for raw_line in ocr_text.splitlines():
        line = re.sub(r"\s{2,}", " ", raw_line).strip()

        if is_noise_line(line) or not re.search(r"[A-Za-z]", line):
            continue

        amount = extract_amount(line)
        if amount is None:
            continue

        quantity = extract_quantity(line)
        item_name = clean_item_name(line, amount, quantity)

        if not item_name or len(item_name) < 2:
            continue

        parsed_items.append(
            {
                "name": item_name,
                "quantity": int(quantity) if float(quantity).is_integer() else quantity,
                "amount": int(amount) if float(amount).is_integer() else round(amount, 2),
            }
        )

    return {
        "date": date,
        "items": parsed_items,
    }


if __name__ == "__main__":
    app.run(debug=True)