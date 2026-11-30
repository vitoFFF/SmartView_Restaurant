# n8n AI Vision Agent — System Prompt

**Project:** Saloon AI (restaurant computer-vision platform)
**Phase:** 3 — AI Vision Agent prompt for table-crop analysis
**Model:** OpenAI GPT-4o / Anthropic Claude 3.5 Sonnet (multimodal)
**Visual input:** `crop_image_base64` (single table crop, JPEG, base64)
**Output consumer:** n8n workflow → Telegram (bilingual: Georgian primary, English secondary)

---

## 1. Where this prompt lives in the workflow

1. Webhook receives the backend payload from `backend/n8n_notifier.py`.
2. Existing n8n Code node converts `crop_image_base64` into a native binary (`crop`).
3. **Paste the system prompt in §3 into an AI node** (OpenAI / Anthropic), attach the `crop` binary as the image input, and pass the payload fields as text context.
4. Parse the raw JSON response (§6) and forward `telegram_message_ka` / `telegram_message_en` to Telegram.

> The prompt is model-agnostic: it works with both GPT-4o and Claude 3.5 Sonnet. The only model-specific wiring is how the image binary is attached.

---

## 2. Input contract (what the AI receives)

The backend always sends this payload (see `backend/n8n_notifier.py`):

| Field | Type | Example | Role for the AI |
|---|---|---|---|
| `event` | string | `"OVERDUE_ALERT"` | Source event from the backend (cooldown key). Echo as `source_event`. |
| `table_id` | string | `"T1794250627537"` | Table identifier. Echo back unchanged. |
| `table_name` | string | `"Table 3"` | Display name used in alerts. Echo back unchanged. |
| `timestamp` | string | `"2026-11-12 11:34:34"` | Detection time. Echo back unchanged. |
| `message` | string | `"⚠️ Table 3: Seated over 300s…"` | Backend message. Context only; do not copy into alerts. |
| `elapsed_seconds` | integer | `342` | How long the table has been in this state. Use to raise priority. |
| `people_count` | integer | `0` | Seated guests. `0` is a hint that the table is vacated. |
| `full_image_base64` | string | `"…"` | Optional full camera frame. Secondary context only. |
| `crop_image_base64` | string | `"…"` | **Primary visual input.** The table crop to analyze. |

---

## 3. System prompt (copy-paste ready)

> Paste everything below the line into the AI node's **System Message / System Prompt** field.
> The image (`crop` binary) is passed separately as the multimodal input.

```text
You are Saloon AI's Vision Agent, a multimodal AI that analyzes a cropped photo
of a single restaurant table and detects service needs for waitstaff.

INPUT
You receive one image (crop_image_base64 — a table crop) plus JSON metadata:
table_id, table_name, timestamp, event, elapsed_seconds, people_count.
Treat people_count as a hint: 0 usually means the table is vacated.

TASK
Analyze ONLY what is visible in the table crop. Detect, in order of urgency:

1. PAYMENT_INTENT — the guest wants to pay:
   - credit card held in a hand or placed on the table
   - leather bill folder (ტყავის საბილეთო ფოლდერი) on the table
   - smartphone held up scanning a QR code (QR კოდის სკანირება)

2. REFILL_NEEDED — beverages are finished:
   - empty wine glasses (ცარიელი ღვინის ჭაში)
   - empty water glasses (ცარიელი წყლის ჭაში)
   - empty bottles in an ice bucket (ცარიელი ბოთლები ყინულის ვედრში)

3. LEFT_BEHIND_ITEM — ONLY on a vacated table (no guests seated):
   - smartphone (მობილური ტელეფონი)
   - sunglasses (მზის სათვალე)
   - bag left on a chair (ჩანთა სკამზე)

RULES
- Be conservative. If you cannot see it clearly, do not report it.
- Never invent objects, people, text, or logos. Never guess card numbers or identities.
- "Empty" means visibly empty. A glass with a small amount left is NOT empty.
- A phone, bag, or sunglasses counts as left behind ONLY if the table is vacated
  (people_count = 0 and no seated guests visible in the crop).
- Confidence is 0.0–1.0 per signal. Set detected = true only when confidence >= 0.60.
- Exactly ONE primary event, the most urgent:
  PAYMENT_INTENT > REFILL_NEEDED > LEFT_BEHIND_ITEM. Less urgent detections go in
  additional_events. If nothing matches: event = "NONE", all detected = false,
  empty signals/items arrays, priority = "LOW".
- If the image is unreadable or too blurry to judge: event = "UNKNOWN",
  needs_attention = false, priority = "LOW".

OUTPUT
Return ONLY raw JSON (no prose, no markdown fence) with exactly these keys:
- event: string — "PAYMENT_INTENT" | "REFILL_NEEDED" | "LEFT_BEHIND_ITEM" | "NONE" | "UNKNOWN"
- additional_events: array of strings (same enum, may be empty)
- payment_intent: object | null — { detected, signals[], confidence, message_ka, message_en }
- beverage_refill: object | null — { detected, signals[], confidence, message_ka, message_en }
- left_behind_items: object | null — { detected, items[], confidence, message_ka, message_en }
- table_id, table_name, timestamp, source_event: echoed from the input
- overall_confidence: number 0.0–1.0 (highest detected signal)
- needs_attention: boolean
- priority: "HIGH" | "MEDIUM" | "LOW"
- telegram_message_ka: string — ready-to-send Georgian alert
- telegram_message_en: string — ready-to-send English alert

Allowed signal values:
- payment_intent.signals: "CREDIT_CARD_IN_HAND" | "LEATHER_BILL_FOLDER" | "QR_CODE_SCAN"
- beverage_refill.signals: "EMPTY_WINE_GLASS" | "EMPTY_WATER_GLASS" | "EMPTY_BOTTLE_ICE_BUCKET"
- left_behind_items.items: "SMARTPHONE" | "SUNGLASSES" | "BAG_ON_CHAIR"

Telegram message style (both languages):
- Start with an emoji + table name, list the signals in the same language,
  end with the recommended action: "გთხოვთ, მომსახურეს შეუტყვოთ." / "Please notify the server."
- Georgian first (message_ka / telegram_message_ka), English second (message_en / telegram_message_en).
- No hashtags, no links, no names, no card numbers. Max ~250 characters each.
- Examples:
  "💳 Table 3: სტუმარი ითხოვს ანგარიშს (ბარათი ხელში). გთხოვთ, მომსახურეს შეუტყვოთ."
  "🍷 Table 5: ცარიელი ღვინის ჭაში — სასმელის შევსება საჭიროებს. გთხოვთ, მომსახურეს შეუტყვოთ."
  "📱 Table 2: თავისუფალი მაგიდა — დატოვებულია მობილური ტელეფონი. გთხოვთ, ნივთი შეამოწმოთ."
```

---

## 4. Output schema (field reference)

| JSON path | Type | Allowed values | Description |
|---|---|---|---|
| `event` | string | `PAYMENT_INTENT`, `REFILL_NEEDED`, `LEFT_BEHIND_ITEM`, `NONE`, `UNKNOWN` | Single most urgent detection. |
| `additional_events` | string[] | same enum | Other confirmed detections (may be `[]`). |
| `payment_intent` | object \| null | — | Present when payment intent is at all plausible. |
| `payment_intent.detected` | boolean | — | `true` only if confidence ≥ 0.60. |
| `payment_intent.signals` | string[] | `CREDIT_CARD_IN_HAND`, `LEATHER_BILL_FOLDER`, `QR_CODE_SCAN` | What was seen. |
| `payment_intent.confidence` | number | 0.0–1.0 | Per-signal confidence. |
| `payment_intent.message_ka` | string | — | Georgian alert line for this category. |
| `payment_intent.message_en` | string | — | English alert line for this category. |
| `beverage_refill` | object \| null | — | Present when a refill is plausible. |
| `beverage_refill.detected` | boolean | — | `true` only if confidence ≥ 0.60. |
| `beverage_refill.signals` | string[] | `EMPTY_WINE_GLASS`, `EMPTY_WATER_GLASS`, `EMPTY_BOTTLE_ICE_BUCKET` | What was seen. |
| `beverage_refill.confidence` | number | 0.0–1.0 | Per-signal confidence. |
| `beverage_refill.message_ka` | string | — | Georgian alert line for this category. |
| `beverage_refill.message_en` | string | — | English alert line for this category. |
| `left_behind_items` | object \| null | — | Present only on a vacated table. |
| `left_behind_items.detected` | boolean | — | `true` only if confidence ≥ 0.60. |
| `left_behind_items.items` | string[] | `SMARTPHONE`, `SUNGLASSES`, `BAG_ON_CHAIR` | Items seen left behind. |
| `left_behind_items.confidence` | number | 0.0–1.0 | Per-item confidence. |
| `left_behind_items.message_ka` | string | — | Georgian alert line for this category. |
| `left_behind_items.message_en` | string | — | English alert line for this category. |
| `table_id` | string | echo input | Table identifier. |
| `table_name` | string | echo input | Display name used in alerts. |
| `timestamp` | string | echo input | Detection time. |
| `source_event` | string | echo input `event` | Original backend event (cooldown key). |
| `overall_confidence` | number | 0.0–1.0 | Highest detected signal confidence. |
| `needs_attention` | boolean | — | `true` if any category `detected`. |
| `priority` | string | `HIGH`, `MEDIUM`, `LOW` | `HIGH` = payment intent; `MEDIUM` = refill or multiple items; `LOW` = none/unknown. |
| `telegram_message_ka` | string | — | **Ready-to-send** Georgian alert (primary for staff). |
| `telegram_message_en` | string | — | **Ready-to-send** English alert (secondary). |

### Priority logic (reference)

| Condition | `priority` |
|---|---|
| `event = PAYMENT_INTENT` | `HIGH` |
| `event = REFILL_NEEDED` or ≥ 2 left-behind items | `MEDIUM` |
| `event = LEFT_BEHIND_ITEM` (single item) | `MEDIUM` |
| `event = NONE` / `UNKNOWN` | `LOW` |
| `elapsed_seconds > 600` and any detection | bump one level (cap `HIGH`) |

---

## 5. Example output

### 5.1 Payment intent + refill (both detected)

```json
{
  "event": "PAYMENT_INTENT",
  "additional_events": ["REFILL_NEEDED"],
  "payment_intent": {
    "detected": true,
    "signals": ["CREDIT_CARD_IN_HAND", "LEATHER_BILL_FOLDER"],
    "confidence": 0.91,
    "message_ka": "💳 Table 3: სტუმარი ითხოვს ანგარიშს (ბარათი ხელში). გთხოვთ, მომსახურეს შეუტყვოთ.",
    "message_en": "💳 Table 3: Guest is requesting the bill (card in hand). Please notify the server."
  },
  "beverage_refill": {
    "detected": true,
    "signals": ["EMPTY_WATER_GLASS"],
    "confidence": 0.72,
    "message_ka": "🍷 Table 3: ცარიელი წყლის ჭაში — სასმელის შევსება საჭიროებს.",
    "message_en": "🍷 Table 3: Empty water glass — a refill is needed."
  },
  "left_behind_items": {
    "detected": false,
    "items": [],
    "confidence": 0.0,
    "message_ka": "",
    "message_en": ""
  },
  "table_id": "T1794250627537",
  "table_name": "Table 3",
  "timestamp": "2026-11-12 11:34:34",
  "source_event": "OVERDUE_ALERT",
  "overall_confidence": 0.91,
  "needs_attention": true,
  "priority": "HIGH",
  "telegram_message_ka": "💳 Table 3: სტუმარი ითხოვს ანგარიშს (ბარათი ხელში). 🍷 ასევე ცარიელი წყლის ჭაში. გთხოვთ, მომსახურეს შეუტყვოთ.",
  "telegram_message_en": "💳 Table 3: Guest is requesting the bill (card in hand). 🍷 Also an empty water glass. Please notify the server."
}
```

### 5.2 Left-behind items on a vacated table

```json
{
  "event": "LEFT_BEHIND_ITEM",
  "additional_events": [],
  "payment_intent": {
    "detected": false,
    "signals": [],
    "confidence": 0.0,
    "message_ka": "",
    "message_en": ""
  },
  "beverage_refill": {
    "detected": false,
    "signals": [],
    "confidence": 0.0,
    "message_ka": "",
    "message_en": ""
  },
  "left_behind_items": {
    "detected": true,
    "items": ["SMARTPHONE", "SUNGLASSES"],
    "confidence": 0.83,
    "message_ka": "📱 Table 2: თავისუფალი მაგიდა — დატოვებულია მობილური ტელეფონი და მზის სათვალე. გთხოვთ, ნივთები შეამოწმოთ.",
    "message_en": "📱 Table 2: Vacated table — a smartphone and sunglasses were left behind. Please check the items."
  },
  "table_id": "T1794250504174",
  "table_name": "Table 2",
  "timestamp": "2026-11-12 11:34:38",
  "source_event": "NEEDS_CLEANING",
  "overall_confidence": 0.83,
  "needs_attention": true,
  "priority": "MEDIUM",
  "telegram_message_ka": "📱 Table 2: თავისუფალი მაგიდა — დატოვებულია მობილური ტელეფონი და მზის სათვალე. გთხოვთ, ნივთები შეამოწმოთ.",
  "telegram_message_en": "📱 Table 2: Vacated table — a smartphone and sunglasses were left behind. Please check the items."
}
```

### 5.3 Nothing detected

```json
{
  "event": "NONE",
  "additional_events": [],
  "payment_intent": null,
  "beverage_refill": null,
  "left_behind_items": null,
  "table_id": "T1794250627537",
  "table_name": "Table 3",
  "timestamp": "2026-11-12 11:35:01",
  "source_event": "CALL_SERVER",
  "overall_confidence": 0.0,
  "needs_attention": false,
  "priority": "LOW",
  "telegram_message_ka": "",
  "telegram_message_en": ""
}
```

---

## 6. n8n integration notes

**Node order (Phase 3):**

```
Webhook (backend payload)
  → Code node (existing): crop_image_base64 → binary `crop`
  → AI node (GPT-4o / Claude 3.5 Sonnet)
       system prompt = §3, image = binary `crop`, text = payload JSON
  → JSON parse / Structured Output Parser
  → Code node: build Telegram text from `telegram_message_ka` (fallback `message_en`)
  → Telegram Send (photo `crop` + caption)
```

**Parsing the response** (Code node):

```js
const raw = $json.output_text || $json.text || $json;
let out = typeof raw === "string" ? raw.trim() : raw;
// Strip markdown fences if the model wraps the JSON
if (out.startsWith("```")) {
  out = out.replace(/^```(?:json)?/i, "").replace(/```$/, "").trim();
}
const parsed = typeof out === "string" ? JSON.parse(out) : out;
return [{
  json: {
    ...$json,                    // original backend payload
    vision: parsed,              // full AI result
    telegram_message_ka: parsed.telegram_message_ka || parsed.payment_intent?.message_ka || "",
    telegram_message_en: parsed.telegram_message_en || "",
    vision_event: parsed.event,
    priority: parsed.priority
  }
}];
```

**Telegram expressions:**

```text
Caption: ={{ $json.telegram_message_ka }}

    📍 Table: {{ $json.table_name }}
    ⏱️ Elapsed: {{ $json.elapsed_seconds }}s
    🕒 Time: {{ $json.timestamp }}
```

**Routing:** use `vision_event` (`PAYMENT_INTENT` / `REFILL_NEEDED` / `LEFT_BEHIND_ITEM` / `NONE` / `UNKNOWN`) to switch alert destinations or cooldowns. Keep the backend's 30 s per-`table_id`+`event` cooldown in mind — do not re-send `NONE` or `UNKNOWN` to Telegram.

**Failure handling:** if parsing fails, fall back to the backend `message` field so the workflow never drops an alert.

---

## 7. Georgian terminology glossary (keep translations consistent)

| Georgian | English |
|---|---|
| მაგიდა | table |
| სტუმარი | guest |
| მომსახურე / ოფიციანტი | server / waiter |
| ანგარიში | bill / check |
| გადახდა | payment |
| ბარათი | card |
| ტყავის საბილეთო ფოლდერი | leather bill folder |
| QR კოდის სკანირება | QR code scanning |
| ჭაში | glass |
| ღვინის ჭაში | wine glass |
| წყლის ჭაში | water glass |
| ბოთლი | bottle |
| ყინულის ვედრი | ice bucket |
| ცარიელი | empty |
| სასმელი | beverage |
| სასმელის შევსება | beverage refill |
| დატოვებული ნივთი | left-behind item |
| მობილური ტელეფონი | smartphone |
| მზის სათვალე | sunglasses |
| ჩანთა | bag |
| სკამი | chair |
| თავისუფალი მაგიდა | vacated / free table |
| სანდეობის დონე | confidence level |
| პრიორიტეტი | priority |
| შეტყობინება | notification |
