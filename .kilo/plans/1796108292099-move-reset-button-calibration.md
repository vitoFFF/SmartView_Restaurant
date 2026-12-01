# Plan: Remove "Calibrate →" from Table Panel, Move "↺ Reset" to Calibration Settings

## Changes Required

### 1. Remove "Calibrate →" button from table panel header
**File:** `frontend/index.html`  
**Line:** 203  
**Action:** Delete the button with `data-i18n="goto_calibration"`

```html
<!-- REMOVE this line (203): -->
<button onclick="setTab('calibration')" class="text-xs font-semibold cursor-pointer border-0 bg-transparent" style="color:var(--gold);" data-i18n="goto_calibration"></button>
```

### 2. Remove "↺ Reset" button from table panel header
**File:** `frontend/index.html`  
**Lines:** 200-202  
**Action:** Delete the entire button element

```html
<!-- REMOVE these lines (200-202): -->
<button onclick="resetLiveFloor()" class="lux-btn-ghost px-2.5 py-1 rounded-lg text-[11px] font-semibold flex items-center gap-1" data-i18n-title="reset_live_tip">
  <span>↺</span><span data-i18n="reset_live_btn"></span>
</button>
```

### 3. Add "↺ Reset" button to calibration settings page (right panel)
**File:** `frontend/index.html`  
**Location:** After line 350 (after "Save All Zones" button in the right calibration panel)  
**Action:** Add new button using existing i18n keys

```html
<!-- ADD after line 350 (after saveAllPolygons button): -->
<div class="flex gap-2 mt-3">
  <button onclick="resetLiveFloor()" class="lux-btn-ghost flex-1 py-2 rounded-xl text-xs font-semibold flex items-center justify-center gap-1" data-i18n-title="reset_live_tip">
    <span>↺</span><span data-i18n="reset_live_btn"></span>
  </button>
</div>
```

## Rationale
- The "Calibrate →" button is redundant since calibration is accessible via the left side panel navigation
- The "Reset" button logically belongs in the calibration settings where table configurations are managed
- Uses existing `resetLiveFloor()` function and i18n keys (`reset_live_btn`, `reset_live_tip`)
- No new logic or functions needed

## Validation
- Verify "Calibrate →" button no longer appears in table panel header
- Verify "↺ Reset" button no longer appears in table panel header  
- Verify "↺ Reset" button appears in calibration settings page (right panel)
- Verify clicking the moved Reset button still calls `resetLiveFloor()` and works correctly