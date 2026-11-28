from dotenv import load_dotenv
from agent import ask

load_dotenv()


def main():
    voice_on = False
    print("Jarvis v1 is running. Type 'voice' to toggle voice mode, 'exit' to quit.\n")

    while True:
        if voice_on:
            # In voice mode, speech is listened to and converted to text
            # voice.py loads a heavy model, so it is imported only when needed
            from voice import record, speech_to_text
            user_text = speech_to_text(record())
            print(f"You: {user_text}")
        else:
            user_text = input("You: ").strip()

        if not user_text:
            continue
        if user_text.lower() == "exit":
            break
        if user_text.lower() == "voice":
            voice_on = not voice_on
            print(f"Voice mode: {'on' if voice_on else 'off'}")
            continue

        answer = ask(user_text)
        print(f"Jarvis: {answer}\n")

        if voice_on:
            from voice import speak
            speak(answer)


if __name__ == "__main__":
    main()
