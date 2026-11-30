# Smart View — Next Updates Roadmap (Luxury UX & High-Revenue SaaS Playbook)

> **Goal:** Evolve Smart View from an impressive edge vision prototype into a premium, high-retention B2B Hospitality SaaS platform that pays for itself within week 1 of installation.

---

## Tier 1 — Immediate "Close-the-Deal" Upgrades (High ROI, Low Effort)

### 1. Lost-Revenue & Dead-Time Calculator (Analytics Upgrade)
- **Why it sells:** Restaurant owners don't buy "average seconds"—they buy money saved.
- **What to build (`backend/storage/database.py` + `Analytics Modal`):**
  - Add configurable `avg_check_per_guest` (e.g., `65 GEL` / `$25`) and `avg_turn_minutes` in Settings.
  - Convert `avg_reset_delay_sec` + `overdue SLA` into concrete money metrics:
    - *"Today: 48 min of dead table reset time ≈ ~2 missed table turns ≈ **~260 GEL** recoverable revenue."*
    - *"Greeting SLA compliance improved from 78% → 94% this week."*
  - One-click **Export Shift Report (PDF / CSV)** in Georgian & English.

### 2. Hostess Stand iPad View (`/host`)
- **Why it feels luxury:** Fine-dining venues run a host/hostess stand at the entrance. Giving them a clean iPad screen elevates the entire brand.
- **What to build (`frontend/host_app.html` + `/host` route):**
  - Ultra-clean layout showing **no camera streams or technical clutter**—only:
    - Available tables grouped by **Seat Capacity & Zone** (`VIP`, `Terrace`, `Main Hall`).
    - **Live Turn-Time ETA (`~11 min left`)** calculated dynamically from `elapsed_seconds` vs historical `avg_stay_minutes` in `history/saloon.db`.
    - Instant **"Reserve / Party Seated"** & **"Priority Clean"** triggers synced to `/waiter`.

### 3. Nightly Executive Telegram / WhatsApp Brief
- **Why owners get hooked:** Owners rarely sit in front of dashboards—they check their phone at 23:30 after closing.
- **What to build (scheduled task in `backend/app.py` + `n8n_listener.py`):**
  - Sends a crisp daily summary at closing time (configurable hour):
    - Total seated sessions & peak hour
    - Avg greeting time & SLA compliance %
    - Avg table reset time & slowest zone
    - Top 3 attention events + link to dashboard

### 4. Production Auth, Role Locks & Watchdog Resilience
- **Why it's mandatory for real venues:** Currently anyone on the Wi-Fi can open `Settings` or delete zones in `Calibration`.
- **What to build:**
  - Lightweight **Manager PIN / JWT Auth** guarding `Calibration`, `Settings`, `/api/cameras` CRUD, and `Reset` actions (while keeping `/waiter` and `/host` fast with station PINs).
  - **Camera Offline Alert:** If `VideoSourceStream.online` drops for `> 60s` on an enabled RTSP feed, emit a `CameraOffline` event to `EventBus` → Telegram alert.
  - Auto-start Windows Service / Docker Compose + `pytest` CI for `TableStateManager` and `process_batch`.

---

## Tier 2 — Revenue-Multiplying AI Features (Justifies Premium Pricing)

### 5. Event-Triggered Multimodal Vision Agent (Upsell + Forgotten Items + Check Intent)
- **Smart cost control:** Do **not** run an LLM on every frame. Trigger **1 table crop** (`extract_table_crop`) from `N8nListener` only on smart moments:
  - **🍷 Drink Upsell Trigger (Direct Revenue Driver):** When a table has been `OCCUPIED > 15 min`, run a periodic check every 10 min for **empty glasses / finished plates** → push gentle nudge to `/waiter`: *"🍷 მაგიდა 3 — ცარიელი ჭიქები, შესთავაზეთ მეორე სასმელი / დესერტი"*. Selling even **1 extra round per table/night** pays for Smart View 5× over.
  - **💳 Check / Bill Intent Detector:** Spot folded check presenters, cards on table, or guests putting jackets on → notify Waiter (*"Check needed"*) + update Host ETA (*"Vacating in ~3 min"*).
  - **📱 Forgotten Item Alert:** When a table transitions `OCCUPIED → NEEDS_CLEANING`, snap 1 crop and check for **phones, bags, keys, or sunglasses** left behind → instant alert to `/waiter` before the guest leaves the building!

### 6. POS Integration & Anti-Theft "Ghost Table" Guard (Massive B2B Closer)
- **Why owners pay big retainers:** In hospitality, staff serving guests without ringing a check ("ghost tables" / cash leakage) costs 3–8% of revenue.
- **What to build (`backend/integrations/pos_bridge.py`):**
  - Integrate popular regional & global POS webhooks/APIs (**Poster POS**, **iiko / Syrve**, **R-Keeper**, **Fina**, **Square**).
  - Match `table_id` occupancy against POS open orders:
    - **Ghost Table Alert:** Smart View detects `OCCUPIED > 15 min` + `waiter_visited = True`, **but POS shows 0 open check** → silent Telegram alert to Owner/Manager!
    - **Bill Closed → Auto-ETA:** When POS marks check paid, Hostess view highlights table as *"Finishing Soon"*.

---

## Tier 3 — Ultra-Luxury Visual & Staff Experience

### 7. Custom Architectural 2D Floorplan Studio (Vector Blueprint Mode)
- **Upgrade `2D გეგმა`:** Replace the blurred camera snapshot backdrop with an optional **true clean architectural blueprint** (custom table shapes: round/rectangle/booth, bar counter, kitchen pass, terrace boundaries, soft ambient glows, and multi-room panorama tabs) so large venues look like a bespoke five-star command center.

### 8. Waiter Accountability & Performance Leaderboard
- **What to build (`waiter_app.html` + `database.py`):**
  - Waiter quick sign-in / station claim (`"გიორგი — Terrace & VIP"`) stored in session.
  - Log `claimed_by`, `claim_delay_sec` (`"მივდივარ!"` tap), and `arrival_confirmed_sec` (verified by Smart View's stationary waiter detector!).
  - Monthly staff leaderboard inside Analytics (fastest greeting, zero SLA misses).

### 9. Privacy-First Luxury Compliance Badge
- **Luxury guest promise:** Edge-only inference (zero video leaves the building), server-side real-time face blur (`privacy_blur`), and zero raw video recording—packaged as a clean **"GDPR / Guest Privacy Certified Edge Processing"** status indicator for high-profile VIP venues.

---

## Tier 4 — Scale From 1 Venue to 100+ Venues (SaaS Business Model)

### 10. Hybrid Edge + Central Cloud SaaS (`app.smartview.ge`)
- **Architecture:**
  - **Edge Node (At Restaurant):** Mini-PC + GTX 1660 Ti / RTX 3060/4060 runs all RTSP decoding + YOLO locally (zero expensive cloud GPU streaming).
  - **Cloud Portal:** Edge nodes push lightweight encrypted JSON state + analytics + occasional alert thumbnails over HTTPS/WSS to a multi-tenant Cloud SaaS dashboard (`PostgreSQL` + `Next.js/FastAPI`), letting franchise owners compare **all branches side-by-side** from anywhere.

### 11. Commercial Pricing & Packaging Blueprint
| Plan | Target Venue | Channels | Key Features | Suggested Pricing |
| :--- | :--- | :--- | :--- | :--- |
| **Bistro Core** | Single Cafe / Bistro | Up to 4 cams | Live Matrix, Luxury Overlay, 1-Step Calibration, `/waiter` App, SQLite Analytics | **$149–$199 / mo** |
| **Grand Dining** | Multi-Hall / Terrace / VIP | Up to 10 cams | + Hostess `/host` ETA, Nightly Telegram Brief, Drink Upsell & Forgotten Item AI | **$349–$499 / mo** |
| **Enterprise / Group** | Hotel F&B & Chains | 10+ cams / Multi-branch | + POS Ghost-Table Guard, Cloud Multi-Branch Portal, Custom Floorplan, SLA Support | **$750–$1,500+ / mo** |
| **Hardware & Onboarding** | Turnkey Install | Edge GPU Box + Setup | Pre-configured GTX/RTX Edge Box, RTSP tuning, zone calibration, staff training | **$900–$2,000 setup** |

---

## Recommended Build Order (Next 4 Sprints)
1. **Sprint 1 (Demo & Sales Weapon):** ROI Dead-Time Money Calculator + Nightly Telegram Executive Brief + PIN Lock for Settings/Calibration.
2. **Sprint 2 (Luxury UX):** Hostess `/host` ETA Kiosk + Clean Vector Architectural 2D Floorplan.
3. **Sprint 3 (High-ARPU AI):** Event-Triggered LLM Vision (Forgotten Items + Empty Glass Upsell + Check Intent) + Waiter Shift Leaderboard.
4. **Sprint 4 (Enterprise & Scale):** Poster / iiko / Syrve POS Ghost-Table Guard + Multi-Venue Cloud Sync.