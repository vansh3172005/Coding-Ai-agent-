"""Test llama3.2:1b as a replacement for llama3.2 (3.2B crashes with VRAM pressure)."""
import ollama

print("=== Testing llama3.2:1b (CPU, ctx=2048) ===")
try:
    r = ollama.chat(
        model="llama3.2:1b",
        messages=[
            {"role": "system", "content": "You are a planning specialist. Be concise."},
            {"role": "user", "content": "Plan a linked list program in Python with insert, delete, display."},
        ],
        options={"num_gpu": 0, "num_ctx": 2048, "num_predict": 1024},
    )
    print(r["message"]["content"][:500])
    print("\nOK")
except Exception as e:
    print(f"FAILED: {e}")
