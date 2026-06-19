"""One-time setup script."""

import subprocess
import sys
from pathlib import Path


def main():
    root = Path(__file__).parent.parent
    data_dirs = ["data/resumes", "data/faiss", "data/screenshots", "data/logs"]
    for d in data_dirs:
        (root / d).mkdir(parents=True, exist_ok=True)
        print(f"Created {d}/")

    env_file = root / ".env"
    if not env_file.exists():
        example = root / ".env.example"
        if example.exists():
            env_file.write_text(example.read_text())
            print("Created .env from .env.example — edit with your details")

    print("\nNext steps:")
    print("  1. Add resume PDFs to data/resumes/")
    print("  2. Edit .env with your profile")
    print("  3. docker compose up -d postgres redis ollama")
    print("  4. pip install -r requirements.txt && playwright install chromium")
    print("  5. uvicorn src.main:app --reload")


if __name__ == "__main__":
    main()
