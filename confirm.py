def ask_permission(question: str) -> bool:
    # A simple y/n question: even in voice mode, answering with the keyboard is the safe choice
    answer = input(f"⚠️  {question} (y/n): ").strip().lower()
    return answer in ("y", "yes")
