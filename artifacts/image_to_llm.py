from ollama import chat

IMAGE_PATH = r"C:\Users\vito\Desktop\R_AI\artifacts\test_crop.jpg"
USE_THINKING = False  # Set True for higher accuracy (uses more tokens & time)

response = chat(
    model="lfm3-vl",
    messages=[
        {
            "role": "user",
            "content": (
                "Look at this image. Is a person raising their hand or arm? "
                "Start your response with YES or NO, then briefly describe what they are doing."
            ),
            "images": [IMAGE_PATH],
        }
    ],
    think=USE_THINKING,
    options={
        "temperature": 0.1,
        "num_predict": 512 if USE_THINKING else 60,
    },
)

content = (response.message.content or "").strip()

if USE_THINKING and response.message.thinking:
    print(f"Thinking: {response.message.thinking.strip()}\n")

print(f"Raw response: {content}")

# Reliable check: looks for leading YES/NO instead of fragile keyword matching
first_word = content.split()[0].strip(".,!?:;").upper() if content else ""
is_raising = first_word == "YES"

print(f"Final Decision: {'YES' if is_raising else 'NO'}")