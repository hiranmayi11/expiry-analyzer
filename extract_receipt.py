from receipt_scanner import ReceiptScanner

scanner = ReceiptScanner()
result = scanner.scan_receipt(r'C:\Users\Gujjari Jahnavi\Downloads\Receipt 2.jpeg')

print('=== EXTRACTION RESULTS ===')
print(f'Success: {result["success"]}')
print(f'Items extracted: {len(result["items"])}')
print()
print('=== EXTRACTED ITEMS ===')
for item in result['items']:
    print(f'- {item["name"]} ({item["category"]}) - Rs.{item["cost"]} - Expiry: {item["expiry_date"]}')
