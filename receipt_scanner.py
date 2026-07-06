"""
Grocery Receipt Scanner
Uses OpenCV for image preprocessing and Tesseract OCR for text extraction.
Extracts only valid grocery items from receipts.
"""

import re
import csv
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple, Any
from difflib import SequenceMatcher
import cv2
import pytesseract
import numpy as np
from pymongo import MongoClient
from pymongo.errors import PyMongoError


# Configuration
DATASET_PATH = Path(__file__).parent / "data" / "food_shelf_life_dataset.csv"
MONGO_URI = "mongodb://localhost:27017/"
DB_NAME = "grocery_receipts"
COLLECTION_NAME = "extracted_items"

# Configure Tesseract path for Windows
TESSERACT_PATH = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH

# Noise patterns to filter out
NOISE_PATTERNS = [
    r"\bgst\b", r"\bcgst\b", r"\bsgst\b", r"\btax\b", r"\btotal\b",
    r"\bsubtotal\b", r"\bgrand total\b", r"\bdiscount\b", r"\bround off\b",
    r"\binvoice\b", r"\bbill no\b", r"\bdate\b", r"\btime\b",
    r"\bphone\b", r"\baddress\b", r"\bcustomer\b", r"\bupi\b",
    r"\bcard\b", r"\bcash\b", r"\bbalance\b", r"\bchange\b",
    r"\bvisa\b", r"\bmastercard\b", r"\bthank\b", r"\bitems?\b",
    r"\bqty\b", r"\bamount\b", r"\bprice\b", r"\bmrp\b",
    r"\bnet\b", r"\bgross\b", r"\bpayable\b", r"\bdue\b"
]

# Grocery item patterns
GROCERY_KEYWORDS = {
    'vegetables': [
        'tomato', 'potato', 'onion', 'carrot', 'cabbage', 'cauliflower',
        'spinach', 'broccoli', 'brinjal', 'ladyfinger', 'lady finger', 'bitter gourd',
        'bottle gourd', 'ridge gourd', 'ridge guard', 'pumpkin', 'cucumber', 'beans',
        'peas', 'corn', 'capsicum', 'bell pepper', 'chilli', 'green chilli', 'garlic',
        'ginger', 'radish', 'beetroot', 'beet root', 'turnip', 'lettuce', 'celery',
        'mushroom', 'okra', 'eggplant', 'zucchini', 'squash',
        'coriander', 'coriander leaves', 'leafy', 'greens', 'mint', 'mint leaves', 'basil',
        'methi', 'methi leaves', 'fenugreek'
    ],
    'fruits': [
        'apple', 'banana', 'mango', 'orange', 'oranges', 'grape', 'grapes', 'watermelon',
        'muskmelon', 'papaya', 'pineapple', 'guava', 'pomegranate',
        'kiwi', 'strawberry', 'blueberry', 'raspberry', 'cherry',
        'pear', 'peach', 'plum', 'apricot', 'fig', 'date',
        'avocado', 'coconut', 'lemon', 'lime', 'grapefruit',
        'sonaka', 'kiran', 'sapota', 'chikoo', 'jamun', 'phalsa'
    ],
    'dairy': [
        'milk', 'curd', 'yogurt', 'cheese', 'butter', 'ghee', 'cream',
        'paneer', 'ice cream', 'lassi', 'buttermilk', 'condensed milk',
        'evaporated milk', 'whipped cream', 'sour cream', 'cottage cheese'
    ],
    'packaged_food': [
        'atta', 'flour', 'rice', 'dal', 'pulses', 'bread', 'biscuit',
        'cookie', 'chips', 'noodles', 'pasta', 'cereal', 'oats',
        'sugar', 'salt', 'spice', 'masala', 'oil', 'ghee', 'honey',
        'jam', 'ketchup', 'sauce', 'pickles', 'tea', 'coffee',
        'chocolate', 'candy', 'soya', 'cornflakes', 'vermicelli',
        'juice', 'drink', 'beverage', 'sprite', 'cola', 'soda', 'minute maid'
    ]
}

# User-specified vegetables and fruits (primary source of truth)
USER_SPECIFIED_VEGETABLES = [
    'lemon', 'cauliflower', 'tomato', 'potato', 'greens', 'methi', 'methi leaves',
    'coriander', 'coriander leaves', 'mint', 'mint leaves', 'cabbage',
    'green chilli', 'lady finger', 'ladyfinger', 'beet root', 'beetroot',
    'carrot', 'ridge gourd', 'ridge guard'
]

USER_SPECIFIED_FRUITS = [
    'banana', 'apple', 'mango', 'papaya', 'watermelon', 'muskmelon',
    'grapes', 'strawberry', 'oranges', 'orange'
]


class ReceiptScanner:
    def __init__(self, mongo_uri: str = MONGO_URI):
        self.mongo_client = MongoClient(mongo_uri)
        self.db = self.mongo_client[DB_NAME]
        self.collection = self.db[COLLECTION_NAME]
        self.shelf_life_rules = self._load_shelf_life_rules()
        
    def _load_shelf_life_rules(self) -> Dict[str, Dict]:
        """Load shelf life rules from CSV dataset."""
        rules = {}
        try:
            with open(DATASET_PATH, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    keyword = row['keyword'].strip().lower()
                    rules[keyword] = {
                        'category': row['category'].strip(),
                        'storage': row['storage'].strip().lower(),
                        'shelf_life_days': int(row['shelf_life_days'])
                    }
        except Exception as e:
            print(f"Warning: Could not load shelf life dataset: {e}")
        return rules
    
    def preprocess_image(self, image_path: str) -> np.ndarray:
        """
        Apply OpenCV preprocessing to improve OCR accuracy.
        Try multiple preprocessing approaches for different receipt formats.
        """
        # Read image
        image = cv2.imread(image_path)
        if image is None:
            raise ValueError(f"Could not read image from {image_path}")
        
        # Convert to grayscale
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        
        # Resize image 2x for better OCR (reverted from 3x)
        height, width = gray.shape
        resized = cv2.resize(gray, (width * 2, height * 2), interpolation=cv2.INTER_CUBIC)
        
        # Apply bilateral filter for edge-preserving smoothing
        filtered = cv2.bilateralFilter(resized, 9, 75, 75)
        
        # Apply contrast enhancement (CLAHE)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
        enhanced = clahe.apply(filtered)
        
        # Apply denoising
        denoised = cv2.fastNlMeansDenoising(enhanced, None, 10, 7, 21)
        
        # Try multiple preprocessing approaches
        # Approach 1: OTSU thresholding (good for high contrast)
        _, thresholded_otsu = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        
        # Approach 2: Adaptive thresholding (good for uneven lighting)
        adaptive = cv2.adaptiveThreshold(denoised, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
        
        # Approach 3: Simple thresholding (good for clean receipts)
        _, simple = cv2.threshold(denoised, 127, 255, cv2.THRESH_BINARY)
        
        # Approach 4: Morphological operations to clean up
        kernel = np.ones((2,2), np.uint8)
        morphed = cv2.morphologyEx(thresholded_otsu, cv2.MORPH_CLOSE, kernel)
        morphed = cv2.morphologyEx(morphed, cv2.MORPH_OPEN, kernel)
        
        # Return morphed as default (most reliable after cleanup)
        return morphed
    
    def extract_text(self, processed_image: np.ndarray) -> str:
        """Extract text from preprocessed image using Tesseract OCR."""
        # Try multiple Tesseract configurations with different PSM modes
        configs = [
            r'--oem 3 --psm 6 -l eng',  # Assume uniform block of text
            r'--oem 3 --psm 4 -l eng',  # Single column of text
            r'--oem 3 --psm 3 -l eng',  # Auto page segmentation
            r'--oem 3 --psm 11 -l eng',  # Sparse text (no lines)
            r'--oem 1 --psm 6 -l eng',  # Legacy engine with uniform block
            r'--oem 3 --psm 13 -l eng',  # Raw line (treat image as single text line)
        ]
        
        best_text = ""
        best_length = 0
        
        for config in configs:
            try:
                text = pytesseract.image_to_string(
                    processed_image,
                    config=config
                )
                # If we got reasonable text, return it
                if len(text.strip()) > best_length:
                    best_text = text
                    best_length = len(text.strip())
            except Exception as e:
                print(f"[ERROR] Tesseract OCR failed with config {config}: {e}")
                continue
        
        # If all configs failed, try with no config
        if not best_text:
            try:
                best_text = pytesseract.image_to_string(processed_image)
            except Exception as e:
                print(f"[ERROR] Tesseract OCR completely failed: {e}")
                return ""
        
        return best_text
    
    def clean_ocr_text(self, text: str) -> str:
        """Clean OCR text by removing garbage characters and formatting."""
        # Remove empty lines
        lines = [line.strip() for line in text.split('\n') if line.strip()]
        
        # Remove duplicate spaces
        cleaned_lines = []
        for line in lines:
            # Replace multiple spaces with single space
            line = re.sub(r'\s{2,}', ' ', line)
            # Remove OCR garbage characters (common OCR errors)
            line = re.sub(r'[^\w\s\-\.\,\:\;\(\)\&\/\%\@\#\$\£\¥]', ' ', line)
            # Keep lines with at least one letter OR decimal numbers (for price lines)
            if re.search(r'[A-Za-z]', line) or re.search(r'\d+\.\d{1,2}', line):
                cleaned_lines.append(line.strip())
        
        return '\n'.join(cleaned_lines)
    
    def is_noise_line(self, line: str) -> bool:
        """Check if a line is noise (GST, TOTAL, etc.)."""
        line_lower = line.lower().strip()
        
        # Check against noise patterns
        for pattern in NOISE_PATTERNS:
            if re.search(pattern, line_lower):
                return True
        
        # Check if line is too short
        if len(line_lower) < 3:
            return True
        
        # Check if line is only numbers/symbols
        if re.match(r'^[\d\s\-\.\:\,\;\(\)\&\/\%\@\#\$\£\¥]+$', line):
            return True
        
        return False
    
    def extract_price(self, line: str) -> Optional[float]:
        """Extract price (Amt/Amount) from a line. Returns None if no valid price found."""
        # Find all decimal numbers in the line (both 1 and 2 decimal places)
        decimal_matches = re.findall(r'(\d+\.\d{1,2})', line)
        
        if decimal_matches:
            # Take the last decimal match as it's likely the final amount (Amt column)
            # In receipts: Rate | Qty | Amt, so Amt is usually the last price
            try:
                price = float(decimal_matches[-1])
                # Reasonable price range for grocery items (5 to 5000)
                if 5 <= price <= 5000:
                    return price
            except ValueError:
                pass
        
        # Try to extract price from patterns like "Rs. 27.57" or "27.57 Rs."
        price_pattern = re.search(r'(?:rs\.?|₹|inr)?\s*(\d+(?:\.\d{1,2})?)', line, re.IGNORECASE)
        if price_pattern:
            try:
                price = float(price_pattern.group(1))
                # Reasonable price range for grocery items (5 to 5000)
                # Exclude single-digit prices (likely serial numbers)
                if 5 <= price <= 5000 and price >= 10:
                    return price
            except ValueError:
                pass
        
        return None
    
    def clean_item_name(self, line: str, price: Optional[float]) -> str:
        """Extract and clean item name from line."""
        # Remove the price from the line
        if price is not None:
            price_str = str(price).replace('.', r'\.')
            line = re.sub(r'(?:rs\.?|₹|inr)?\s*' + price_str + r'\s*$', '', line, flags=re.IGNORECASE)
        
        # Remove OCR noise patterns at the beginning (very minimal)
        noise_patterns = [
            r'^\d+\s+',  # Remove leading numbers like "6 "
            r'^[a-z]{1,2}\s*\|\s*\d+\s*',  # "Fi | 4"
            r'^[a-z]{1,3}\s+',  # Remove very short patterns at beginning
        ]
        for pattern in noise_patterns:
            line = re.sub(pattern, '', line, flags=re.IGNORECASE)
        
        # Remove quantity patterns
        line = re.sub(r'\bqty\s*[:x-]?\s*\d+(?:\.\d+)?\b', '', line, flags=re.IGNORECASE)
        line = re.sub(r'\bx\s*\d+(?:\.\d+)?\b', '', line, flags=re.IGNORECASE)
        line = re.sub(r'\b\d+(?:\.\d+)?\s*(?:kg|g|gm|gms|l|lt|ltr|ml|pcs?|pc|pack|box|doz|dozen)\b', '', line, flags=re.IGNORECASE)
        
        # Remove HSN codes and other alphanumeric codes
        line = re.sub(r'HSN\s*:\s*\d+', '', line, flags=re.IGNORECASE)
        line = re.sub(r'\d{8,}', '', line)  # Remove long numbers (likely codes)
        line = re.sub(r'\b\d{6,7}\b', '', line)  # Remove 6-7 digit codes
        
        # Remove common non-grocery words
        non_grocery_words = [
            'phone', 'mobile', 'sim', 'recharge', 'bill', 'invoice', 'cash', 'card',
            'upi', 'payment', 'balance', 'change', 'thank', 'customer', 'store',
            'shop', 'market', 'super', 'mall', 'center', 'centre'
        ]
        for word in non_grocery_words:
            line = re.sub(r'\b' + word + r'\b', '', line, flags=re.IGNORECASE)
        
        # Clean up whitespace and special characters
        line = re.sub(r'[^\w\s]', ' ', line)
        line = re.sub(r'\s+', ' ', line)
        line = line.strip()
        
        return line
    
    def fuzzy_match(self, text: str, keyword: str, threshold: float = 0.6) -> bool:
        """Check if text fuzzy matches a keyword using sequence matching."""
        return SequenceMatcher(None, text.lower(), keyword.lower()).ratio() >= threshold
    
    def classify_item(self, item_name: str) -> str:
        """Classify item into Vegetable, Fruit, Dairy, Packaged Food, or Other."""
        item_lower = item_name.lower()
        
        # Check each category with fuzzy matching
        for category, keywords in GROCERY_KEYWORDS.items():
            for keyword in keywords:
                # Direct match
                if keyword in item_lower:
                    # Map to required category names
                    if category == 'vegetables':
                        return 'Vegetable'
                    elif category == 'fruits':
                        return 'Fruit'
                    elif category == 'dairy':
                        return 'Dairy'
                    elif category == 'packaged_food':
                        return 'Packaged Food'
                
                # Fuzzy match for OCR errors
                if self.fuzzy_match(item_lower, keyword, threshold=0.7):
                    if category == 'vegetables':
                        return 'Vegetable'
                    elif category == 'fruits':
                        return 'Fruit'
                    elif category == 'dairy':
                        return 'Dairy'
                    elif category == 'packaged_food':
                        return 'Packaged Food'
        
        # Check shelf life dataset for additional classification
        for keyword, rule in self.shelf_life_rules.items():
            if keyword in item_lower:
                category = rule['category'].lower()
                if 'vegetable' in category or 'veg' in category:
                    return 'Vegetable'
                elif 'fruit' in category:
                    return 'Fruit'
                elif 'dairy' in category:
                    return 'Dairy'
                elif 'bakery' in category or 'canned' in category or 'beverage' in category:
                    return 'Packaged Food'
            
            # Fuzzy match with shelf life dataset
            if self.fuzzy_match(item_lower, keyword, threshold=0.7):
                category = rule['category'].lower()
                if 'vegetable' in category or 'veg' in category:
                    return 'Vegetable'
                elif 'fruit' in category:
                    return 'Fruit'
                elif 'dairy' in category:
                    return 'Dairy'
                elif 'bakery' in category or 'canned' in category or 'beverage' in category:
                    return 'Packaged Food'
        
        return 'Other'
    
    def extract_purchase_date(self, ocr_text: str) -> Optional[datetime]:
        """Extract the purchase date from OCR text."""
        lines = ocr_text.split('\n')
        for line in lines:
            line = line.strip()
            # Look for date patterns like "Date 31-05-26" or "Date 07-06-26"
            if 'date' in line.lower():
                # Try to extract date in DD-MM-YY format
                date_match = re.search(r'(\d{1,2}-\d{1,2}-\d{2,4})', line)
                if date_match:
                    date_str = date_match.group(1)
                    try:
                        # Parse DD-MM-YY or DD-MM-YYYY format
                        parts = date_str.split('-')
                        day = int(parts[0])
                        month = int(parts[1])
                        year = int(parts[2])
                        # Handle 2-digit years
                        if year < 100:
                            if year >= 50:
                                year += 1900
                            else:
                                year += 2000
                        return datetime(year, month, day)
                    except (ValueError, IndexError):
                        continue
        return None
    
    def calculate_expiry_date(self, item_name: str, category: str, purchase_date: Optional[datetime] = None) -> str:
        """Calculate expiry date based on category and shelf life dataset using fuzzy matching."""
        if purchase_date is None:
            purchase_date = datetime.now()
        
        # Check shelf life dataset with fuzzy matching
        item_lower = item_name.lower()
        best_match = None
        best_ratio = 0.0
        
        for keyword, rule in self.shelf_life_rules.items():
            # Exact match
            if keyword in item_lower:
                shelf_life = rule['shelf_life_days']
                expiry = purchase_date + timedelta(days=shelf_life)
                return expiry.strftime('%Y-%m-%d')
            
            # Fuzzy match
            ratio = SequenceMatcher(None, item_lower, keyword).ratio()
            if ratio > best_ratio and ratio > 0.6:  # Threshold for fuzzy matching
                best_ratio = ratio
                best_match = rule
        
        # Use best fuzzy match if found
        if best_match:
            shelf_life = best_match['shelf_life_days']
            expiry = purchase_date + timedelta(days=shelf_life)
            return expiry.strftime('%Y-%m-%d')
        
        # Default expiry based on category
        if category == 'Vegetable':
            # Use default for vegetables (3-7 days)
            expiry = purchase_date + timedelta(days=5)
        elif category == 'Fruit':
            # Use default for fruits (5-10 days)
            expiry = purchase_date + timedelta(days=7)
        elif category == 'Dairy':
            # Dairy: 5 days default
            expiry = purchase_date + timedelta(days=5)
        elif category == 'Packaged Food':
            # Packaged Food: 30 days default
            expiry = purchase_date + timedelta(days=30)
        else:
            # Other: 7 days default
            expiry = purchase_date + timedelta(days=7)
        
        return expiry.strftime('%Y-%m-%d')
    
    def extract_grocery_items(self, ocr_text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Extract only user-specified fruits and vegetables from OCR text. Returns items and debug info."""
        extracted_items = []
        debug_info = []
        seen_items = set()  # Track duplicates
        
        # Extract purchase date from OCR text
        purchase_date = self.extract_purchase_date(ocr_text)
        if purchase_date:
            debug_info.append(f"Using purchase date from bill: {purchase_date.strftime('%Y-%m-%d')}")
        else:
            purchase_date = datetime.now()
            debug_info.append(f"Could not extract purchase date from bill, using today's date: {purchase_date.strftime('%Y-%m-%d')}")
        
        lines = ocr_text.split('\n')
        
        debug_info.append(f"Total OCR lines: {len(lines)}")
        debug_info.append("First 20 lines of OCR text:")
        for i, line in enumerate(lines[:20]):
            debug_info.append(f"Line {i}: {line}")
        
        # First pass: identify lines with prices and their context
        price_lines = []
        used_lines = set()  # Track which lines have been used as item names to avoid duplicates
        
        # First pass: Find item names and their prices
        # Handle two formats:
        # 1. Item name and price on same line
        # 2. Item name on one line, prices on subsequent lines (Rate, Qty, Amt)
        # DISABLED: First pass is picking up Rate instead of Amt. Rely on second pass instead.
        # for i, line in enumerate(lines):
        #     line = line.strip()
        #     if len(line) < 3:
        #         continue
        #     
        #     # Stop processing if we hit the footer section
        #     if 'Counter' in line or 'Tot Bags' in line or 'Tot Qty' in line or 'You Save' in line:
        #         break
        #     
        #     # Check if this line looks like an item name (has letters, no obvious price)
        #     if re.search(r'[A-Za-z]', line) and self.extract_price(line) is None:
        #         # This might be an item name - look ahead for prices
        #         if i not in used_lines:
        #             debug_info.append(f"Checking line {i}: '{line}' as potential item name")
        #             # Look at next few lines for prices (Rate, Qty, Amt pattern)
        #             prices_found = []
        #             for offset in range(1, 6):  # Check up to 5 lines ahead
        #                 if i + offset < len(lines):
        #                     next_line = lines[i + offset].strip()
        #                     line_prices = re.findall(r'(\d+\.\d{1,2})', next_line)
        #                     if line_prices:
        #                         prices_found.extend([float(p) for p in line_prices])
        #                     # Stop if we hit a header or noise line
        #                     if self.is_noise_line(next_line):
        #                         break
        #             
        #             debug_info.append(f"Line {i} '{line}' found prices: {prices_found}")
        #             
        #             # If we found prices, use the last one as Amt
        #             if prices_found:
        #                 price = prices_found[-1]
        #                 cleaned_name = self.clean_item_name(line, price)
        #                 if len(cleaned_name) >= 2:
        #                     price_lines.append({
        #                         'name': cleaned_name,
        #                         'price': price,
        #                         'line': line,
        #                         'line_index': i
        #                     })
        #                     used_lines.add(i)
        #                     debug_info.append(f"First pass found: {cleaned_name} with price {price} (from line {i})")
        #     
        #     # Also handle the case where price is on the same line as item name
        #     # Only do this if the line wasn't already processed in the first pass
        #     if i not in used_lines:
        #         line_prices = re.findall(r'(\d+\.\d{1,2})', line)
        #         if line_prices:
        #             # Use the last price (likely Amt column)
        #             price = float(line_prices[-1])
        #             
        #             # Look at previous lines for item name (check up to 3 lines back)
        #             item_name = ""
        #             for offset in range(1, 4):  # Check 1, 2, and 3 lines back
        #                 if i - offset >= 0 and (i-offset) not in used_lines:
        #                     prev_line = lines[i-offset].strip()
        #                     # Check if previous line looks like an item name (has letters, no obvious price)
        #                     if re.search(r'[A-Za-z]', prev_line) and self.extract_price(prev_line) is None:
        #                         # Also check it's not a header or noise
        #                         if not self.is_noise_line(prev_line) and len(prev_line) > 2:
        #                             # Clean the item name
        #                             cleaned_name = self.clean_item_name(prev_line, price)
        #                             # Only use if it looks like a reasonable item name
        #                             if len(cleaned_name) >= 2:
        #                                 item_name = cleaned_name
        #                                 used_lines.add(i-offset)  # Mark this line as used
        #                                 break  # Use the first valid item name found
        #             
        #             # If no item name in previous lines, try current line
        #             if not item_name or len(item_name) < 2:
        #                 item_name = self.clean_item_name(line, price)
        #             
        #             if item_name and len(item_name) >= 2:
        #                 price_lines.append({
        #                     'name': item_name,
        #                     'price': price,
        #                     'line': line,
        #                     'line_index': i  # Track line index for better price lookup
        #                 })
        
        debug_info.append(f"Found {len(price_lines)} lines with prices and potential item names")
        
        for item_data in price_lines:
            item_name = item_data['name']
            price = item_data['price']
            
            debug_info.append(f"Processing: {item_name} with price {price} (from line {item_data['line_index']})")
            
            # Clean item name
            item_name = self.clean_item_name(item_name, price)
            
            # Validate item name
            if len(item_name) < 3:
                debug_info.append(f"Skipping (name too short): {item_name}")
                continue
            
            # Check if item name contains at least 2 letters (filter out pure numbers/codes)
            letter_count = sum(1 for c in item_name if c.isalpha())
            if letter_count < 2:
                debug_info.append(f"Skipping (not enough letters): {item_name}")
                continue
            
            # Check if item name is mostly letters (filter out codes/numbers)
            if len(item_name) > 0 and letter_count / len(item_name) < 0.3:
                debug_info.append(f"Skipping (too many numbers/symbols): {item_name}")
                continue
            
            debug_info.append(f"Cleaned item name: {item_name}")
            
            # Check if item exists in user-specified vegetables or fruits
            item_lower = item_name.lower()
            found_in_user_list = False
            category = None
            
            # Check user-specified vegetables with stricter matching
            for veg in USER_SPECIFIED_VEGETABLES:
                # Exact match
                if veg in item_lower:
                    found_in_user_list = True
                    category = 'Vegetable'
                    debug_info.append(f"Found in user-specified vegetables: {veg}")
                    break
                # Stricter fuzzy match (higher threshold)
                if self.fuzzy_match(item_lower, veg, threshold=0.7):
                    found_in_user_list = True
                    category = 'Vegetable'
                    debug_info.append(f"Fuzzy match in user-specified vegetables: {veg} (threshold 0.7)")
                    break
                # Check if item name contains any part of the vegetable name (only if item name is long enough)
                if len(item_lower) >= 4 and any(word in item_lower for word in veg.split()):
                    found_in_user_list = True
                    category = 'Vegetable'
                    debug_info.append(f"Partial match in user-specified vegetables: {veg}")
                    break
                # Very lenient fuzzy match for corrupted text (lower threshold)
                if self.fuzzy_match(item_lower, veg, threshold=0.4):
                    found_in_user_list = True
                    category = 'Vegetable'
                    debug_info.append(f"Lenient fuzzy match in user-specified vegetables: {veg} (threshold 0.4)")
                    break
            
            # Check user-specified fruits with stricter matching
            if not found_in_user_list:
                for fruit in USER_SPECIFIED_FRUITS:
                    # Exact match
                    if fruit in item_lower:
                        found_in_user_list = True
                        category = 'Fruit'
                        debug_info.append(f"Found in user-specified fruits: {fruit}")
                        break
                    # Stricter fuzzy match (higher threshold)
                    if self.fuzzy_match(item_lower, fruit, threshold=0.7):
                        found_in_user_list = True
                        category = 'Fruit'
                        debug_info.append(f"Fuzzy match in user-specified fruits: {fruit} (threshold 0.7)")
                        break
                    # Check if item name contains any part of the fruit name (only if item name is long enough)
                    if len(item_lower) >= 4 and any(word in item_lower for word in fruit.split()):
                        found_in_user_list = True
                        category = 'Fruit'
                        debug_info.append(f"Partial match in user-specified fruits: {fruit}")
                        break
                    # Very lenient fuzzy match for corrupted text (lower threshold)
                    if self.fuzzy_match(item_lower, fruit, threshold=0.4):
                        found_in_user_list = True
                        category = 'Fruit'
                        debug_info.append(f"Lenient fuzzy match in user-specified fruits: {fruit} (threshold 0.4)")
                        break
            
            # If not found in user lists, still extract if it looks like a grocery item
            if not found_in_user_list:
                # Check for grocery-related keywords in the line
                grocery_keywords = ['kg', 'pc', 'nos', 'gm', 'ml', 'l', 'litre', 'pack', 'bundle', 'bunch']
                line_lower = item_data['line'].lower()
                has_grocery_keyword = any(keyword in line_lower for keyword in grocery_keywords)
                
                if has_grocery_keyword:
                    # Extract as unknown category for user to review
                    category = 'Unknown'
                    found_in_user_list = True
                    debug_info.append(f"Extracting as unknown (has grocery keyword): {item_name}")
                else:
                    debug_info.append(f"Ignoring (not in user-specified vegetables/fruits): {item_name}")
                    continue
            
            # Filter out items that look like totals or non-grocery items
            if re.match(r'^[\d\s_\-]+$', item_name):
                debug_info.append(f"Skipping (looks like total/code): {item_name}")
                continue
            
            # Skip if price is zero
            if price == 0:
                debug_info.append(f"Skipping (price is zero): {item_name}")
                continue
            
            # Handle duplicates
            item_key = f"{item_name.lower()}_{price}"
            if item_key in seen_items:
                debug_info.append(f"Skipping duplicate: {item_name}")
                continue
            seen_items.add(item_key)
            
            # Calculate expiry date using shelf-life dataset or default
            shelf_life_days = None
            
            # Try to get shelf-life from dataset
            for keyword, rule in self.shelf_life_rules.items():
                if keyword in item_lower or self.fuzzy_match(item_lower, keyword, threshold=0.7):
                    shelf_life_days = rule['shelf_life_days']
                    debug_info.append(f"Found shelf-life in dataset: {shelf_life_days} days")
                    break
            
            # Default shelf-life if not found in dataset
            if shelf_life_days is None:
                if category == 'Vegetable':
                    shelf_life_days = 5  # Default for vegetables
                    debug_info.append(f"Using default vegetable shelf-life: 5 days")
                elif category == 'Fruit':
                    shelf_life_days = 7  # Default for fruits
                    debug_info.append(f"Using default fruit shelf-life: 7 days")
                else:
                    shelf_life_days = 7  # Default for unknown items
                    debug_info.append(f"Using default shelf-life for unknown item: 7 days")
            
            # Calculate expiry date using purchase date from bill
            base_date = purchase_date if purchase_date else datetime.now()
            expiry_date = (base_date + timedelta(days=shelf_life_days)).strftime('%Y-%m-%d')
            debug_info.append(f"Calculated expiry date for {item_name}: {expiry_date} (shelf life: {shelf_life_days} days)")
            
            extracted_items.append({
                'name': item_name,
                'cost': price,
                'category': category,
                'expiry_date': expiry_date
            })
            debug_info.append(f"Added item: {item_name}, {category}, {price}, expiry: {expiry_date}")
        
        debug_info.append(f"Total extracted items (user-specified vegetables/fruits only): {len(extracted_items)}")
        
        # Third pass: Extract items based on serial numbers and context DISABLED
        # This was causing too many false positives with corrupted OCR text
        # serial_pattern = re.compile(r'^(\d+)\s+(.+)$')
        # for i, line in enumerate(lines):
        #     line = line.strip()
        #     match = serial_pattern.match(line)
        #     if match:
        #         serial_num = match.group(1)
        #         item_text = match.group(2)
        #         
        #         # Look for price in next few lines
        #         item_price = None
        #         for offset in range(1, 4):
        #             if i + offset < len(lines):
        #                 price = self.extract_price(lines[i + offset])
        #                 if price is not None and price > 0:
        #                     item_price = price
        #                     break
        #         
        #         if item_price:
        #             # Clean the item name
        #             cleaned_name = self.clean_item_name(item_text, item_price)
        #             
        #             # Validate item name
        #             if len(cleaned_name) >= 2:
        #                 letter_count = sum(1 for c in cleaned_name if c.isalpha())
        #                 if letter_count >= 2:
        #                     # Try to match to user-specified items
        #                     item_lower = cleaned_name.lower()
        #                     found_in_user_list = False
        #                     category = None
        #                     
        #                     # Check vegetables with very lenient matching
        #                     for veg in USER_SPECIFIED_VEGETABLES:
        #                         if veg in item_lower or self.fuzzy_match(item_lower, veg, threshold=0.3):
        #                             # Additional validation: check if the match makes sense
        #                             # Only accept if the item name has some resemblance to the target
        #                             # and is not too short
        #                             if len(cleaned_name) >= 4 and letter_count >= 4:
        #                                 found_in_user_list = True
        #                                 category = 'Vegetable'
        #                                 debug_info.append(f"Serial number match in vegetables: {cleaned_name} -> {veg}")
        #                                 break
        #                     
        #                     # Check fruits with very lenient matching
        #                     if not found_in_user_list:
        #                         for fruit in USER_SPECIFIED_FRUITS:
        #                             if fruit in item_lower or self.fuzzy_match(item_lower, fruit, threshold=0.3):
        #                                 # Additional validation: check if the match makes sense
        #                                 # Only accept if the item name has some resemblance to the target
        #                                 # and is not too short
        #                                 if len(cleaned_name) >= 4 and letter_count >= 4:
        #                                     found_in_user_list = True
        #                                     category = 'Fruit'
        #                                     debug_info.append(f"Serial number match in fruits: {cleaned_name} -> {fruit}")
        #                                     break
        #                     
        #                     # If matched, add to extracted items
        #                     if found_in_user_list:
        #                         # Check for duplicates
        #                         item_key = f"{cleaned_name.lower()}_{item_price}"
        #                         if item_key not in seen_items:
        #                             # Calculate expiry date
        #                             shelf_life_days = 5 if category == 'Vegetable' else 7
        #                             base_date = purchase_date if purchase_date else datetime.now()
        #                             expiry_date = (base_date + timedelta(days=shelf_life_days)).strftime('%Y-%m-%d')
        #                             
        #                             extracted_items.append({
        #                                 'name': cleaned_name.title(),
        #                                 'cost': item_price,
        #                                 'category': category,
        #                                 'expiry_date': expiry_date
        #                             })
        #                             seen_items.add(item_key)
        #                             debug_info.append(f"Added item from serial number: {cleaned_name}, {category}, {item_price}")
        #                     else:
        #                         debug_info.append(f"Serial number item not matched: {cleaned_name}")
        
        # Second pass: Look for user-specified items even without prices (strict extraction)
        # Use fuzzy matching to handle corrupted OCR text
        all_text = ' '.join(lines).lower()
        for veg in USER_SPECIFIED_VEGETABLES:
            # Check if this item was already extracted (using fuzzy matching to catch variants)
            already_extracted = False
            for item in extracted_items:
                # Check for exact match or fuzzy match (to catch "beet root" vs "beetroot")
                if veg in item['name'].lower() or item['name'].lower() in veg:
                    already_extracted = True
                    break
                if self.fuzzy_match(veg.lower(), item['name'].lower(), threshold=0.85):
                    already_extracted = True
                    break
            if not already_extracted:
                # Use fuzzy matching to find the item in corrupted text
                found = False
                if veg in all_text:
                    found = True
                else:
                    # Try fuzzy matching with each line - use higher threshold to avoid false matches
                    for line in lines:
                        if self.fuzzy_match(veg.lower(), line.lower(), threshold=0.7):
                            found = True
                            break
                
                if found:
                    # Try to find price from nearby lines
                    item_price = self.find_price_for_item(veg, lines)
                    if item_price is None:
                        item_price = 0.0
                    
                    # Skip if price is zero or unrealistic
                    if item_price == 0 or item_price > 500:
                        debug_info.append(f"Skipping (invalid price in second pass): {veg}, price: {item_price}")
                        continue
                    
                    # Use shelf-life from dataset if available, else default
                    shelf_life_days = 5  # Default for vegetables
                    for keyword, rule in self.shelf_life_rules.items():
                        if keyword in veg.lower() or self.fuzzy_match(veg.lower(), keyword, threshold=0.7):
                            shelf_life_days = rule['shelf_life_days']
                            break
                    
                    base_date = purchase_date if purchase_date else datetime.now()
                    expiry_date = (base_date + timedelta(days=shelf_life_days)).strftime('%Y-%m-%d')
                    extracted_items.append({
                        'name': veg.title(),
                        'cost': item_price,
                        'category': 'Vegetable',
                        'expiry_date': expiry_date
                    })
                    debug_info.append(f"Added item without direct price match (strict extraction): {veg}, price: {item_price}")
        
        for fruit in USER_SPECIFIED_FRUITS:
            # Check if this item was already extracted (using fuzzy matching to catch variants)
            already_extracted = False
            for item in extracted_items:
                # Check for exact match or fuzzy match (to catch variants)
                if fruit in item['name'].lower() or item['name'].lower() in fruit:
                    already_extracted = True
                    break
                if self.fuzzy_match(fruit.lower(), item['name'].lower(), threshold=0.85):
                    already_extracted = True
                    break
            if not already_extracted:
                # Use fuzzy matching to find the item in corrupted text
                found = False
                if fruit in all_text:
                    found = True
                else:
                    # Try fuzzy matching with each line - use higher threshold to avoid false matches
                    for line in lines:
                        if self.fuzzy_match(fruit.lower(), line.lower(), threshold=0.7):
                            found = True
                            break
                
                if found:
                    # Try to find price from nearby lines
                    item_price = self.find_price_for_item(fruit, lines)
                    if item_price is None:
                        item_price = 0.0
                    
                    # Skip if price is zero or unrealistic
                    if item_price == 0 or item_price > 500:
                        debug_info.append(f"Skipping (invalid price in second pass): {fruit}, price: {item_price}")
                        continue
                    
                    # Use shelf-life from dataset if available, else default
                    shelf_life_days = 7  # Default for fruits
                    for keyword, rule in self.shelf_life_rules.items():
                        if keyword in fruit.lower() or self.fuzzy_match(fruit.lower(), keyword, threshold=0.7):
                            shelf_life_days = rule['shelf_life_days']
                            break
                    
                    base_date = purchase_date if purchase_date else datetime.now()
                    expiry_date = (base_date + timedelta(days=shelf_life_days)).strftime('%Y-%m-%d')
                    extracted_items.append({
                        'name': fruit.title(),
                        'cost': item_price,
                        'category': 'Fruit',
                        'expiry_date': expiry_date
                    })
                    debug_info.append(f"Added item without direct price match (strict extraction): {fruit}, price: {item_price}")
        
        debug_info.append(f"Total extracted items after strict extraction: {len(extracted_items)}")
        return extracted_items, debug_info
    
    def find_price_for_item(self, item_name: str, lines: List[str]) -> Optional[float]:
        """Find price (Amt/Amount) for an item by looking at nearby lines in the OCR text."""
        item_lower = item_name.lower()
        
        for i, line in enumerate(lines):
            if item_lower in line.lower():
                # Check the current line and nearby lines for prices
                # Look ahead (up to 4 lines) to find the actual amount
                # Prioritize the last price found as it's likely the Amt column
                prices_found = []
                for offset in range(-1, 5):  # Check 1 line before and 4 lines after
                    if 0 <= i + offset < len(lines):
                        # Stop if we hit a header or summary line
                        check_line = lines[i + offset].strip()
                        if 'Counter' in check_line or 'Tot Bags' in check_line or 'Tot Qty' in check_line or 'You Save' in check_line:
                            break
                        if 'CGST' in check_line or 'SGST' in check_line or 'Value' in check_line:
                            break
                        if 'HSN' in check_line or 'GST' in check_line:
                            # Don't break, just skip this line but continue looking
                            continue
                        line_prices = re.findall(r'(\d+\.\d{1,2})', check_line)
                        if line_prices:
                            prices_found.extend([float(p) for p in line_prices])
                
                # Return the last price found (likely the Amt column)
                if prices_found:
                    return prices_found[-1]
        
        # If exact match fails, try fuzzy matching with higher threshold to avoid false matches
        for i, line in enumerate(lines):
            if self.fuzzy_match(item_lower, line.lower(), threshold=0.7):
                # Check the current line and nearby lines for prices
                # Prioritize the last price found as it's likely the Amt column
                prices_found = []
                for offset in range(-1, 5):  # Check 1 line before and 4 lines after
                    if 0 <= i + offset < len(lines):
                        # Stop if we hit a header or summary line
                        check_line = lines[i + offset].strip()
                        if 'Counter' in check_line or 'Tot Bags' in check_line or 'Tot Qty' in check_line or 'You Save' in check_line:
                            break
                        if 'CGST' in check_line or 'SGST' in check_line or 'Value' in check_line:
                            break
                        if 'HSN' in check_line or 'GST' in check_line:
                            # Don't break, just skip this line but continue looking
                            continue
                        line_prices = re.findall(r'(\d+\.\d{1,2})', check_line)
                        if line_prices:
                            prices_found.extend([float(p) for p in line_prices])
                
                # Return the last price found (likely the Amt column)
                if prices_found:
                    return prices_found[-1]
        
        return None
    
    def store_in_mongodb(self, items: List[Dict[str, Any]]) -> bool:
        """Store extracted items in MongoDB."""
        if not items:
            return False
        
        try:
            result = self.collection.insert_many(items)
            return len(result.inserted_ids) > 0
        except PyMongoError as e:
            print(f"MongoDB error: {e}")
            return False
    
    def scan_receipt(self, image_path: str) -> Dict[str, Any]:
        """
        Main function to scan a receipt and extract grocery items.
        
        Args:
            image_path: Path to the receipt image (JPG, JPEG, PNG)
        
        Returns:
            Dict with success status and extracted items or message
        """
        debug_info = []
        
        # Also write to file for debugging
        debug_log_path = Path(__file__).parent / "debug_log.txt"
        
        try:
            debug_info.append(f"Starting receipt scan for: {image_path}")
            
            # Step 1: Preprocess image
            debug_info.append("Step 1: Preprocessing image...")
            processed_image = self.preprocess_image(image_path)
            debug_info.append("Image preprocessing complete")
            
            # Step 2: Extract text using OCR
            debug_info.append("Step 2: Extracting text with Tesseract OCR...")
            raw_text = self.extract_text(processed_image)
            debug_info.append(f"OCR extracted {len(raw_text)} characters")
            debug_info.append(f"First 500 chars of raw OCR text: {raw_text[:500]}")
            
            # Write raw OCR to file
            with open(debug_log_path, 'w', encoding='utf-8') as f:
                f.write(f"RAW OCR TEXT ({len(raw_text)} chars):\n")
                f.write(raw_text)
                f.write("\n\n" + "="*50 + "\n\n")
            
            # Step 3: Clean OCR text
            debug_info.append("Step 3: Cleaning OCR text...")
            cleaned_text = self.clean_ocr_text(raw_text)
            debug_info.append(f"Cleaned text length: {len(cleaned_text)}")
            debug_info.append(f"First 500 chars of cleaned text: {cleaned_text[:500]}")
            
            # Write cleaned text to file
            with open(debug_log_path, 'a', encoding='utf-8') as f:
                f.write(f"CLEANED OCR TEXT ({len(cleaned_text)} chars):\n")
                f.write(cleaned_text)
                f.write("\n\n" + "="*50 + "\n\n")
            
            # Step 4: Extract grocery items
            debug_info.append("Step 4: Extracting grocery items...")
            grocery_items, extraction_debug = self.extract_grocery_items(cleaned_text)
            debug_info.extend(extraction_debug)
            
            # Write extraction debug to file
            with open(debug_log_path, 'a', encoding='utf-8') as f:
                f.write("EXTRACTION DEBUG:\n")
                f.write("\n".join(extraction_debug))
                f.write("\n\n" + "="*50 + "\n\n")
            
            # Step 5: Check if any items were found
            if not grocery_items:
                debug_info.append("No grocery items found")
                return {
                    "success": True,
                    "message": "Receipt scanned successfully but no valid grocery items were found.",
                    "debug": debug_info
                }
            
            # Step 6: Store in MongoDB
            debug_info.append("Step 6: Storing in MongoDB...")
            self.store_in_mongodb(grocery_items)
            
            # Step 7: Return results
            debug_info.append(f"Step 7: Returning results with {len(grocery_items)} items")
            return {
                "success": True,
                "items": grocery_items,
                "debug": debug_info
            }
            
        except Exception as e:
            debug_info.append(f"Exception during scan: {str(e)}")
            import traceback
            debug_info.append(traceback.format_exc())
            
            # Write error to file
            with open(debug_log_path, 'a', encoding='utf-8') as f:
                f.write(f"ERROR: {str(e)}\n")
                f.write(traceback.format_exc())
            
            return {
                "success": False,
                "error": f"Error scanning receipt: {str(e)}",
                "debug": debug_info
            }


def scan_receipt_image(image_path: str, mongo_uri: str = MONGO_URI) -> Dict[str, Any]:
    """
    Convenience function to scan a receipt image.
    
    Args:
        image_path: Path to the receipt image
        mongo_uri: MongoDB connection URI
    
    Returns:
        Dict with success status and extracted items
    """
    scanner = ReceiptScanner(mongo_uri)
    return scanner.scan_receipt(image_path)


if __name__ == "__main__":
    # Test the scanner
    import sys
    if len(sys.argv) > 1:
        result = scan_receipt_image(sys.argv[1])
        print(result)
    else:
        print("Usage: python receipt_scanner.py <image_path>")
