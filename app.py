import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict
import uuid
import hashlib

from flask import Flask, request, jsonify, render_template, redirect, url_for, send_from_directory, session
from werkzeug.utils import secure_filename
from functools import wraps

from backend import (
    DATASET_PATH,
    build_expiry_alerts,
    determine_expiry_state,
    get_shelf_life_days,
    load_shelf_life_rules,
    parse_receipt_ocr_text,
)
from receipt_scanner import ReceiptScanner


BASE_DIR = Path(__file__).parent
DEFAULT_STORAGE = "pantry"
DEFAULT_EXPIRY_DAYS = 7

DATA_FILE = BASE_DIR / "items.json"
USERS_FILE = BASE_DIR / "users.json"

app = Flask(__name__, template_folder='templates', static_folder='static')
app.secret_key = 'expiry-analyzer-secret-key-2024'

# Configure upload folder and allowed extensions
UPLOAD_FOLDER = BASE_DIR / "uploads"
UPLOAD_FOLDER.mkdir(exist_ok=True)
ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png'}
app.config['UPLOAD_FOLDER'] = str(UPLOAD_FOLDER)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size

shelf_life_rules = load_shelf_life_rules(DATASET_PATH)
receipt_scanner = ReceiptScanner()

def allowed_file(filename):
    """Check if file has allowed extension."""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def load_items():
    if DATA_FILE.exists():
        with open(DATA_FILE, 'r') as f:
            return json.load(f)
    return []

def save_items(items):
    with open(DATA_FILE, 'w') as f:
        json.dump(items, f, indent=2)

def load_users():
    if USERS_FILE.exists():
        with open(USERS_FILE, 'r') as f:
            return json.load(f)
    return []

def save_users(users):
    with open(USERS_FILE, 'w') as f:
        json.dump(users, f, indent=2)

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login_page'))
        return f(*args, **kwargs)
    return decorated_function

items = load_items()
users = load_users()


def infer_category(item_name: str) -> str:
    normalized_name = item_name.strip().lower()

    for (keyword, _storage), rule in shelf_life_rules.items():
        if keyword == normalized_name or keyword in normalized_name:
            return rule.category

    return "Uncategorized"


def infer_storage_and_expiry_days(item_name: str) -> tuple[str, int]:
    normalized_name = item_name.strip().lower()

    for storage in ("pantry", "fridge", "freezer"):
        shelf_life_days = get_shelf_life_days(normalized_name, storage, shelf_life_rules)
        if shelf_life_days is not None:
            return storage, shelf_life_days

    for (keyword, storage), rule in shelf_life_rules.items():
        if keyword in normalized_name:
            return storage, rule.shelf_life_days

    return DEFAULT_STORAGE, DEFAULT_EXPIRY_DAYS


def serialize_item(item: Dict[str, Any]) -> Dict[str, Any]:
    serialized = dict(item)
    serialized["_id"] = str(serialized["_id"])

    created_at = serialized.get("created_at")
    if created_at is not None and hasattr(created_at, "isoformat"):
        serialized["created_at"] = created_at.isoformat()

    return serialized


def enrich_item_with_expiry_state(item: Dict[str, Any]) -> Dict[str, Any]:
    serialized = serialize_item(item)
    state = determine_expiry_state(serialized)
    serialized["status"] = state["status"]
    serialized["overdue_days"] = state["overdue_days"]
    serialized["days_left"] = state["days_left"]
    serialized["alert_type"] = state["alert_type"]
    serialized["alert_message"] = state["alert_message"]
    return serialized


@app.route("/style.css")
def serve_style() -> Any:
    return send_from_directory(BASE_DIR, "style.css")


@app.route("/script.js")
def serve_script() -> Any:
    return send_from_directory(BASE_DIR, "script.js")


@app.route("/login.html")
def serve_login() -> Any:
    return send_from_directory(BASE_DIR, "login.html")


@app.route("/signup.html")
def serve_signup() -> Any:
    return send_from_directory(BASE_DIR, "signup.html")


@app.route("/scan-bill.html")
@login_required
def serve_scan_bill() -> Any:
    return send_from_directory(BASE_DIR / "static", "scan-bill.html")


@app.route("/icons/<path:filename>")
def serve_icons(filename: str) -> Any:
    return send_from_directory(BASE_DIR / "icons", filename)


@app.route("/")
def root() -> Any:
    if 'user_id' in session:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login_page"))


@app.route("/dashboard")
@login_required
def dashboard():
    return render_template("index.html")


@app.route("/api/items", methods=["GET"])
def get_items() -> Any:
    global items
    # Reload items from file to ensure we have the latest data
    items = load_items()
    return jsonify([enrich_item_with_expiry_state(item) for item in items])


@app.route("/api/items", methods=["POST"])
def create_item() -> Any:
    global items
    # Reload items from file to ensure we have the latest data
    items = load_items()
    payload = request.get_json(silent=True) or {}

    name = str(payload.get("name", "")).strip()
    purchase_date = str(payload.get("purchaseDate", "")).strip()
    category = str(payload.get("category", "Uncategorized")).strip() or "Uncategorized"
    storage = str(payload.get("storage", DEFAULT_STORAGE)).strip().lower() or DEFAULT_STORAGE
    quantity = str(payload.get("quantity", "1 unit")).strip() or "1 unit"
    price = float(payload.get("price", 0) or 0)
    used = bool(payload.get("used", False))

    if not name or not purchase_date:
        return jsonify({"error": "name and purchaseDate are required."}), 400

    try:
        purchase = datetime.strptime(purchase_date, "%Y-%m-%d")
    except ValueError:
        return jsonify({"error": "purchaseDate must use YYYY-MM-DD format."}), 400

    # Prevent duplicates within 10 seconds (to prevent rapid double-clicks)
    current_time = datetime.utcnow()
    for item in items:
        if (item.get("name") == name and 
            item.get("purchase_date") == purchase_date and
            item.get("category") == category and
            item.get("price") == price):
            # Check if created within last 10 seconds
            try:
                item_created = datetime.fromisoformat(item.get("created_at", ""))
                if (current_time - item_created).total_seconds() < 10:
                    return jsonify({"error": "Duplicate item detected. Please wait."}), 400
            except:
                pass

    # Always auto-calculate expiry date using shelf-life dataset
    inferred_storage, shelf_life_days = infer_storage_and_expiry_days(name)
    storage = storage if storage != DEFAULT_STORAGE else inferred_storage
    expiry = purchase + timedelta(days=shelf_life_days)
    expiry_date = expiry.strftime("%Y-%m-%d")

    # Infer category if not provided
    if category == "Uncategorized":
        category = infer_category(name)

    item_document = {
        "_id": str(len(items) + 1),
        "name": name,
        "category": category,
        "storage": storage,
        "quantity": quantity,
        "purchase_date": purchase.strftime("%Y-%m-%d"),
        "expiry_date": expiry_date,
        "used": used,
        "cost": price,
        "price": price,
        "overdue_days": 0,
        "created_at": datetime.utcnow().isoformat(),
        "source": "manual_entry" if not payload.get("from_receipt") else "receipt_scan",
    }

    state = determine_expiry_state(item_document)
    item_document["status"] = state["status"]
    item_document["overdue_days"] = state["overdue_days"]

    items.append(item_document)
    save_items(items)
    return jsonify(enrich_item_with_expiry_state(item_document)), 201


@app.route("/api/items/batch", methods=["POST"])
def create_items_batch() -> Any:
    global items
    # Reload items from file to ensure we have the latest data
    items = load_items()
    payload = request.get_json(silent=True) or {}
    
    items_to_add = payload.get("items", [])
    
    if not items_to_add:
        return jsonify({"error": "No items provided."}), 400
    
    success_count = 0
    fail_count = 0
    added_items = []
    
    # Use a set to track hashes of items being added in this batch
    batch_hashes = set()
    
    # Also track hashes of items added in the last 30 seconds from existing items
    current_time = datetime.utcnow()
    recent_hashes = set()
    for item in items:
        try:
            item_created = datetime.fromisoformat(item.get("created_at", ""))
            if (current_time - item_created).total_seconds() < 30:
                item_hash = hashlib.md5(f"{item.get('name')}_{item.get('category')}_{item.get('purchase_date')}_{item.get('price')}".encode()).hexdigest()
                recent_hashes.add(item_hash)
        except:
            pass
    
    for item_data in items_to_add:
        name = str(item_data.get("name", "")).strip()
        purchase_date = str(item_data.get("purchaseDate", "")).strip()
        category = str(item_data.get("category", "Uncategorized")).strip() or "Uncategorized"
        storage = str(item_data.get("storage", DEFAULT_STORAGE)).strip().lower() or DEFAULT_STORAGE
        quantity = str(item_data.get("quantity", "1 unit")).strip() or "1 unit"
        price = float(item_data.get("price", 0) or 0)
        used = bool(item_data.get("used", False))
        expiry_date_from_request = str(item_data.get("expiryDate", "")).strip()
        
        if not name or not purchase_date:
            fail_count += 1
            continue
        
        try:
            purchase = datetime.strptime(purchase_date, "%Y-%m-%d")
        except ValueError:
            fail_count += 1
            continue
        
        # Prevent duplicates using hash
        item_hash = hashlib.md5(f"{name}_{category}_{purchase_date}_{price}".encode()).hexdigest()
        
        # Check if this item is already in the current batch
        if item_hash in batch_hashes:
            fail_count += 1
            continue
        
        # Check if this item was added in the last 30 seconds
        if item_hash in recent_hashes:
            fail_count += 1
            continue
        
        batch_hashes.add(item_hash)
        
        # Use expiry_date from request if provided (from receipt scan), otherwise calculate
        if expiry_date_from_request:
            expiry_date = expiry_date_from_request
        else:
            # Always auto-calculate expiry date using shelf-life dataset
            inferred_storage, shelf_life_days = infer_storage_and_expiry_days(name)
            storage = storage if storage != DEFAULT_STORAGE else inferred_storage
            expiry = purchase + timedelta(days=shelf_life_days)
            expiry_date = expiry.strftime("%Y-%m-%d")
        
        # Infer category if not provided
        if category == "Uncategorized":
            category = infer_category(name)
        
        item_document = {
            "_id": str(len(items) + len(added_items) + 1),
            "name": name,
            "category": category,
            "storage": storage,
            "quantity": quantity,
            "purchase_date": purchase.strftime("%Y-%m-%d"),
            "expiry_date": expiry_date,
            "used": used,
            "cost": price,
            "price": price,
            "overdue_days": 0,
            "created_at": datetime.utcnow().isoformat(),
            "source": "manual_entry" if not item_data.get("from_receipt") else "receipt_scan",
        }
        
        state = determine_expiry_state(item_document)
        item_document["status"] = state["status"]
        item_document["overdue_days"] = state["overdue_days"]
        
        added_items.append(item_document)
        success_count += 1
    
    # Add all items to the list and save
    items.extend(added_items)
    save_items(items)
    
    return jsonify({
        "success_count": success_count,
        "fail_count": fail_count,
        "items": [enrich_item_with_expiry_state(item) for item in added_items]
    }), 201


@app.route("/api/items/<item_id>", methods=["PATCH"])
def update_item(item_id: str) -> Any:
    global items
    payload = request.get_json(silent=True) or {}
    updates: Dict[str, Any] = {}

    if "used" in payload:
        updates["used"] = bool(payload.get("used"))

    if not updates:
        return jsonify({"error": "No valid fields provided for update."}), 400

    existing_item = next((item for item in items if item["_id"] == item_id), None)
    if not existing_item:
        return jsonify({"error": "Item not found."}), 404

    merged_item = {**existing_item, **updates}
    state = determine_expiry_state(merged_item)
    updates["status"] = state["status"]
    updates["overdue_days"] = state["overdue_days"]

    existing_item.update(updates)
    save_items(items)
    return jsonify(enrich_item_with_expiry_state(existing_item))


@app.route("/api/items/<item_id>", methods=["DELETE"])
def delete_item(item_id: str) -> Any:
    global items
    existing_item = next((item for item in items if item["_id"] == item_id), None)
    if not existing_item:
        return jsonify({"error": "Item not found."}), 404

    items = [item for item in items if item["_id"] != item_id]
    save_items(items)
    return jsonify({"success": True, "deleted_id": item_id})


@app.route("/api/items/delete-all", methods=["DELETE"])
def delete_all_items() -> Any:
    global items
    items = []
    save_items(items)
    return jsonify({"success": True, "message": "All items deleted successfully"})


@app.route("/api/alerts", methods=["GET"])
def get_alerts() -> Any:
    items = list(items_collection.find().sort("created_at", -1))
    return jsonify({"alerts": build_expiry_alerts(items)})


@app.route("/api/parse-receipt", methods=["POST"])
def parse_receipt() -> Any:
    payload = request.get_json(silent=True) or {}
    raw_text = str(payload.get("text", "")).strip()

    if not raw_text:
        return jsonify({"error": "text is required."}), 400

    return jsonify(parse_receipt_ocr_text(raw_text))


@app.route("/api/scan-receipt", methods=["POST"])
def scan_receipt() -> Any:
    """Scan uploaded receipt image and extract grocery items."""
    
    # Check if file is present
    if 'receipt' not in request.files:
        return jsonify({"error": "No file uploaded. Please provide a receipt image."}), 400
    
    file = request.files['receipt']
    
    # Check if filename is empty
    if file.filename == '':
        return jsonify({"error": "No file selected."}), 400
    
    # Check file extension
    if not allowed_file(file.filename):
        return jsonify({"error": "Invalid file type. Only JPG, JPEG, and PNG images are allowed."}), 400
    
    try:
        # Save uploaded file
        filename = secure_filename(f"{uuid.uuid4()}_{file.filename}")
        file_path = UPLOAD_FOLDER / filename
        file.save(str(file_path))
        
        # Scan receipt using receipt scanner
        result = receipt_scanner.scan_receipt(str(file_path))
        
        # Clean up uploaded file
        try:
            os.remove(file_path)
        except:
            pass
        
        # If scan failed
        if not result.get("success"):
            return jsonify(result), 400
        
        # If no grocery items found
        if "message" in result:
            return jsonify(result)
        
        # Return extracted items without adding to database (to prevent duplicates)
        extracted_items = result.get("items", [])
        
        # Return clean items without any MongoDB ObjectIds
        clean_extracted_items = []
        for item in extracted_items:
            clean_item = {
                "name": item["name"],
                "cost": item["cost"],
                "category": item["category"],
                "expiry_date": item["expiry_date"],
                "purchase_date": result.get("purchase_date")  # Include purchase date from bill
            }
            clean_extracted_items.append(clean_item)
        
        return jsonify({
            "success": True,
            "items": clean_extracted_items,
            "message": f"Successfully extracted {len(extracted_items)} grocery items from receipt."
        })
        
    except Exception as e:
        return jsonify({"error": f"Error processing receipt: {str(e)}"}), 500
@app.route("/")
def home():
    return render_template("index.html")

# Authentication routes
@app.route("/login")
def login_page():
    return render_template("login.html")

@app.route("/signup")
def signup_page():
    return render_template("signup.html")

@app.route("/profile")
def profile_page():
    if 'user_id' not in session:
        return redirect(url_for('login_page'))
    user_id = session['user_id']
    user = next((u for u in users if u['id'] == user_id), None)
    if not user:
        return redirect(url_for('login_page'))
    return render_template("profile.html", user=user)

@app.route("/api/signup", methods=["POST"])
def signup():
    global users
    payload = request.get_json(silent=True) or {}
    
    username = str(payload.get("username", "")).strip()
    email = str(payload.get("email", "")).strip()
    password = str(payload.get("password", "")).strip()
    
    if not username or not email or not password:
        return jsonify({"error": "Username, email, and password are required."}), 400
    
    # Check if username or email already exists
    for user in users:
        if user['username'] == username:
            return jsonify({"error": "Username already exists."}), 400
        if user['email'] == email:
            return jsonify({"error": "Email already exists."}), 400
    
    # Create new user
    new_user = {
        "id": str(uuid.uuid4()),
        "username": username,
        "email": email,
        "password": hash_password(password),
        "created_at": datetime.utcnow().isoformat()
    }
    
    users.append(new_user)
    save_users(users)
    
    return jsonify({"success": True, "message": "Account created successfully."})

@app.route("/api/login", methods=["POST"])
def login():
    global users
    payload = request.get_json(silent=True) or {}
    
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", "")).strip()
    
    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400
    
    # Find user
    user = next((u for u in users if u['username'] == username), None)
    
    if not user or user['password'] != hash_password(password):
        return jsonify({"error": "Invalid username or password."}), 401
    
    # Set session
    session['user_id'] = user['id']
    session['username'] = user['username']
    
    return jsonify({"success": True, "message": "Login successful."})

@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"success": True, "message": "Logout successful."})

@app.route("/api/user-info", methods=["GET"])
@login_required
def user_info():
    if 'username' in session:
        return jsonify({"username": session['username']})
    return jsonify({"error": "User not logged in"}), 401

if __name__ == "__main__":
    app.run(debug=True, port=5001)
