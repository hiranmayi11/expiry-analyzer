# Grocery Receipt Scanner - Setup Guide

## Overview
This is a highly accurate Grocery Receipt Scanner that uses OpenCV for image preprocessing and Tesseract OCR for text extraction. It extracts only valid grocery items from receipt images and classifies them into categories with expiry date estimation.

## Prerequisites

### System Dependencies
1. **Tesseract OCR** - Must be installed on your system
   - **Windows**: Download from [UB-Mannheim/tesseract](https://github.com/UB-Mannheim/tesseract/wiki)
   - Install and add to system PATH
   - **Configured path**: `C:\Program Files\Tesseract-OCR\tesseract.exe`

2. **MongoDB** - Required for storing extracted items
   - Download from [MongoDB Community Server](https://www.mongodb.com/try/download/community)
   - Install and start MongoDB service
   - **Installation path**: `C:\Program Files\MongoDB`
   - Default connection: `mongodb://localhost:27017/`

3. **Python 3.8+** - Required for running the application

## Installation Steps

### 1. Install Python Dependencies
```bash
cd "c:/Users/Gujjari Jahnavi/OneDrive/Documents/extracted project/TBP Project_zip/Expiry Analyzer project"
pip install -r requirements.txt
```

### 2. Verify Tesseract Installation
```bash
tesseract --version
```
If not found, add Tesseract to your system PATH:
- Windows: Add `C:\Program Files\Tesseract-OCR` to PATH
- Or specify path in code: `pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'`

### 3. Start MongoDB
```bash
# Windows Service
net start MongoDB

# Or run manually
mongod --dbpath "C:\data\db"
```

### 4. Configure Tesseract Path (if needed)
Edit `receipt_scanner.py` and add this after imports if Tesseract is not in PATH:
```python
import pytesseract
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
```

## Usage

### Start the Flask Application
```bash
python app.py
```
The application will start on `http://127.0.0.1:5000`

### API Endpoint: Scan Receipt

**Endpoint**: `POST /api/scan-receipt`

**Request**: Multipart form data with file
- Key: `receipt`
- File types: JPG, JPEG, PNG
- Max size: 16MB

**Example using cURL**:
```bash
curl -X POST -F "receipt=@receipt.jpg" http://127.0.0.1:5000/api/scan-receipt
```

**Example using JavaScript**:
```javascript
const formData = new FormData();
formData.append('receipt', fileInput.files[0]);

fetch('/api/scan-receipt', {
    method: 'POST',
    body: formData
})
.then(response => response.json())
.then(data => console.log(data));
```

### Response Format

**Success with items**:
```json
{
  "success": true,
  "items": [
    {
      "name": "Tomato",
      "cost": 30,
      "category": "Vegetable",
      "expiry_date": "2026-06-08"
    },
    {
      "name": "Milk",
      "cost": 55,
      "category": "Dairy",
      "expiry_date": "2026-06-10"
    }
  ],
  "message": "Successfully extracted 2 grocery items from receipt."
}
```

**No items found**:
```json
{
  "success": true,
  "message": "Receipt scanned successfully but no valid grocery items were found."
}
```

**Error**:
```json
{
  "success": false,
  "error": "Error processing receipt: [error message]"
}
```

## Features

### Image Preprocessing (OpenCV)
- Convert to grayscale
- Resize image 2x for better OCR
- Denoise using Non-local Means Denoising
- Increase contrast using CLAHE
- Adaptive thresholding for text extraction

### OCR Text Extraction (Tesseract)
- Multi-language support (English + Hindi)
- Configured for receipt text layout
- High accuracy mode

### Grocery Item Extraction
- Filters out non-grocery items (GST, TAX, TOTAL, etc.)
- Supports multi-word item names
- Handles OCR spelling mistakes
- Removes duplicate items
- Extracts item name and price

### Item Classification
- **Vegetable**: Tomatoes, potatoes, onions, etc.
- **Fruit**: Apples, bananas, mangoes, etc.
- **Dairy**: Milk, cheese, butter, etc.
- **Packaged Food**: Atta, rice, bread, biscuits, etc.
- **Other**: Items not matching above categories

### Expiry Date Estimation
- Uses shelf-life dataset for accurate expiry dates
- Fallback defaults:
  - Vegetables: 5 days
  - Fruits: 7 days
  - Dairy: 5 days
  - Packaged Food: 30 days
  - Other: 7 days

### MongoDB Integration
- Stores extracted items in MongoDB
- Database: `grocery_receipts`
- Collection: `extracted_items`

### Supported Item Formats
- Tomato 30
- Potato 40
- Milk 55
- Fresh Milk 55
- Aashirvaad Atta 420
- Tata Salt 25

## Troubleshooting

### Tesseract not found
```
pytesseract.pytesseract.TesseractNotFoundError: tesseract is not installed or it's not in your PATH
```
**Solution**: Install Tesseract OCR and add to system PATH, or specify path in code.

### MongoDB connection failed
```
pymongo.errors.ServerSelectionTimeoutError
```
**Solution**: Ensure MongoDB is running and accessible at `mongodb://localhost:27017/`

### No items extracted
**Possible causes**:
- Receipt image quality is poor
- Receipt format is not supported
- Items are not in grocery categories
**Solution**: Try with a clearer image or check if items match grocery keywords.

### OpenCV import error
```
ImportError: DLL load failed
```
**Solution**: Reinstall opencv-python:
```bash
pip uninstall opencv-python
pip install opencv-python
```

## Testing

### Test with Sample Receipt
```python
from receipt_scanner import scan_receipt_image

result = scan_receipt_image("path/to/receipt.jpg")
print(result)
```

### Test API Endpoint
```bash
# Start the server
python app.py

# In another terminal, test with a receipt image
curl -X POST -F "receipt=@test_receipt.jpg" http://127.0.0.1:5000/api/scan-receipt
```

## File Structure
```
Expiry Analyzer project/
├── app.py                      # Flask application with API endpoints
├── backend.py                  # Backend logic for expiry tracking
├── receipt_scanner.py          # Receipt scanning module (NEW)
├── requirements.txt            # Python dependencies (UPDATED)
├── data/
│   └── food_shelf_life_dataset.csv  # Shelf life dataset
├── uploads/                    # Temporary upload folder
├── templates/                  # HTML templates
├── static/                     # Static files (CSS, JS)
└── items.json                  # Local item storage
```

## Notes
- The scanner prioritizes accuracy over quantity
- Uncertain detections are skipped instead of storing incorrect products
- No mock data or placeholder values are used
- All extracted items are validated against grocery keywords
- Duplicate items are automatically removed
