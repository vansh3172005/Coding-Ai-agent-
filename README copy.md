# Documents Folder

Drop images or documents here for OCR text extraction.

## Supported Formats
- PNG, JPG, JPEG, BMP, TIFF, WebP

## How to Use

### Option 1: CLI flag
```bash
python master_agent.py --ocr documents/my_image.png --request "explain this code"
```

### Option 2: Scan entire folder
```bash
python master_agent.py --ocr-dir --request "summarize these documents"
```

### Option 3: Standalone OCR
```bash
python ocr_reader.py documents/my_image.png
python ocr_reader.py documents/   # reads all files
```

The extracted text will be passed as context to the AI agent alongside your request.
