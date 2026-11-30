import ollama

response = ollama.chat(
    model='lfm3-vl',
    messages=[{
        'role': 'user',
        'content': 'Describe what the person in this image is doing with their hands or arms.',
        'images': [r"C:\Users\vito\Desktop\R_AI\artifacts\test_crop.jpg"]
    }],
    options={
        'temperature': 0.1,
        'num_predict': 50
    }
)

content = response.get('message', {}).get('content', '').strip().lower()
print(f"Raw description: {content}")

# Match multi-word action phrases to prevent false positives from "hands on table"
waving_phrases = [
    "wave", "waving", "waved",
    "raised", "raising", "hand in the air", "hands in the air",
    "arm in the air", "arms in the air", "arm up", "hand up",
    "reaching up", "gesturing"
]

is_waving = any(phrase in content for phrase in waving_phrases)
print(f"Result: {'YES' if is_waving else 'NO'}")