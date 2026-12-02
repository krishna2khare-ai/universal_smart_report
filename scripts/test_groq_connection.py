
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.services.smart_report.generation.llm_client import (
    generate_completion,
)


def main():
    print("Testing Groq API connection...")

    answer = generate_completion(
        system_prompt="You are a helpful AI assistant.",
        user_prompt="Explain what RAG means in two sentences.",
    )

    print("\nGROQ CONNECTION SUCCESSFUL")
    print("-" * 50)
    print(answer)


if __name__ == "__main__":
    main()
