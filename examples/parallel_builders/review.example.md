# Audit: tip_07 (fictional example)

Verdict: FIX-THEN-PUBLISH. Score 8/10.

The auditor is read-only: this file is its only write. Builders' claims were checked again, not trusted.

## Fixes

Text fixes, applied with `python -m videoengine.fixes_json` (each `old` must occur exactly once):

```json
{"fixes": [
  {"id": "tip_07_hi", "field": "description",
   "old": "पहले downloads folder साफ़ करो, वहाँ",
   "new": "पहले downloads folder साफ़ करें, वहाँ",
   "why": "polite form throughout"},
  {"id": "tip_07_hi", "field": "description",
   "old": "#PhoneStorage #फ़ोनटिप्स #Shorts",
   "new": "#PhoneStorage #फ़ोनटिप्स #StorageFull #PhoneTips #MobileTips #मोबाइलटिप्स #SmartphoneTips #TechTipsHindi #ClearCache #FreeUpSpace #PhoneSlow #AndroidTips #PhoneCleanup #HindiShorts #HindiExplainer #JaankariHindiMein #जानकारी #UsefulTips #DidYouKnow #EverydayTech #QuickTips #Shorts",
   "why": "hashtag line had 3; the gate needs 20-30"},
  {"id": "tip_07_en", "field": "tags", "old": "phone storage", "new": "",
   "why": "same search as 'phone storage full'"}
]}
```

## Checks

1. Facts: the one claim (old downloads take space) is in the quoted source line.
2. Hook: 5 words, a "do this" hook, spoken by 3.0 s, on frame 0.
3. Length: EN 31.2 s, HI 34.8 s.
4. Edges: left and right scans clean on both.
5. Hashtags and tags: EN passes the gate. HI fails it (3 hashtags) until fix 2 is applied.

## Marker

No re-render is needed. After the fixes are applied and the gate passes, the coordinator sets `audit_marker` on
each job to the string below, with the MD5 of the staged mp4 it was given:

- EN: `"OK (audit PUBLISH-OK after text fixes; mp4 md5 <staged EN md5>)"`
- HI: `"OK (audit PUBLISH-OK after text fixes; mp4 md5 <staged HI md5>)"`
