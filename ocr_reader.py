"""
OCR Document Reader for AI Agent System

Reads text from images and PDFs using easyocr.
Supports: PNG, JPG, JPEG, BMP, TIFF, WebP

Usage:
    # As a module
    from ocr_reader import read_document, read_folder

    text = read_document("path/to/image.png")
    all_text = read_folder("documents/")

    # Standalone
    python ocr_reader.py path/to/image.png
    python ocr_reader.py documents/    # reads all files in folder
"""

import os
import sys


def _ensure_easyocr():
    """Install easyocr if not available."""
    try:
        import easyocr
        return easyocr
    except ImportError:
        print("Installing easyocr (first-time setup, may take a minute)...")
        import subprocess
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "easyocr"],
            check=True, capture_output=True
        )
        import easyocr
        return easyocr


# Supported file extensions
SUPPORTED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".tif", ".webp"}
SUPPORTED_EXTS = SUPPORTED_IMAGE_EXTS  # PDF support can be added later


def read_document(filepath, languages=None):
    """
    Extract text from an image file using OCR.

    Args:
        filepath: Path to the image file
        languages: List of language codes (default: ["en"])

    Returns:
        Extracted text as a string, or empty string on failure
    """
    if languages is None:
        languages = ["en"]

    filepath = os.path.abspath(filepath)

    if not os.path.exists(filepath):
        print(f"Error: File not found: {filepath}")
        return ""

    _, ext = os.path.splitext(filepath)
    if ext.lower() not in SUPPORTED_EXTS:
        print(f"Error: Unsupported file type: {ext}")
        print(f"Supported: {', '.join(sorted(SUPPORTED_EXTS))}")
        return ""

    try:
        easyocr = _ensure_easyocr()
        reader = easyocr.Reader(languages, gpu=False, verbose=False)
        results = reader.readtext(filepath)

        # Extract text with confidence filtering
        lines = []
        for bbox, text, confidence in results:
            if confidence > 0.3:  # Filter low-confidence noise
                lines.append(text)

        return "\n".join(lines).strip()

    except Exception as e:
        print(f"OCR Error: {e}")
        return ""


def read_folder(folder_path="documents", languages=None):
    """
    Read all supported image files in a folder and extract text.

    Args:
        folder_path: Path to the folder containing images
        languages: List of language codes (default: ["en"])

    Returns:
        Combined text from all documents, with file headers
    """
    folder_path = os.path.abspath(folder_path)

    if not os.path.exists(folder_path):
        print(f"Folder not found: {folder_path}")
        return ""

    if not os.path.isdir(folder_path):
        # Single file passed instead of folder
        return read_document(folder_path, languages)

    all_results = []

    for filename in sorted(os.listdir(folder_path)):
        _, ext = os.path.splitext(filename)
        if ext.lower() in SUPPORTED_EXTS:
            filepath = os.path.join(folder_path, filename)
            print(f"  Reading: {filename}...")
            text = read_document(filepath, languages)
            if text:
                all_results.append(f"=== {filename} ===\n{text}")
            else:
                all_results.append(f"=== {filename} ===\n(no text extracted)")

    if not all_results:
        print(f"No supported files found in {folder_path}")
        return ""

    return "\n\n".join(all_results)


# ============================
# STANDALONE USAGE
# ============================
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python ocr_reader.py <file_or_folder>")
        print(f"Supported formats: {', '.join(sorted(SUPPORTED_EXTS))}")
        sys.exit(1)

    target = sys.argv[1]

    if os.path.isdir(target):
        text = read_folder(target)
    else:
        text = read_document(target)

    if text:
        print("\n--- Extracted Text ---")
        print(text)
    else:
        print("No text could be extracted.")
