# Backend Performance Report

**Date:** 2026-12-18
**Scope:** FastAPI backend: upload processing, OCR, page preview, edit, export
**Status:** Changes are implemented in the working tree; not yet committed or deployed

---

## 1. Summary

The main editing flow was timed end to end before and after the changes. Every slow step got faster:

| Step | Before | After | Change |
|---|---|---|---|
| Text PDF upload | 1.5–3.0 s | 0.3 s | about 5–10× faster |
| Image upload (OCR) | 14.4 s | 4.6 s | about 3× faster |
| 5-page scanned PDF upload (OCR) | 32.7 s | 16.0 s | about 2× faster |
| Preview after an edit (PDF) | 1.0–2.1 s, slower with every edit | 0.5 s, stays flat | about 2–4× faster |
| Preview after an edit (scanned PDF) | 1.4–2.1 s | 0.9–1.0 s | about 2× faster |
| Preview after an edit (JPEG image) | 0.65–0.9 s | 0.18–0.29 s | about 3× faster |
| Export (JPEG image) | 0.68–0.73 s | 0.47 s | about 1.5× faster |
| Export (PDF) | 1.5–1.8 s | 0.75 s | about 2× faster |
| Export (scanned PDF) | 2.3 s | 1.3 s | about 1.8× faster |

These did not change and were already fast: get document, get model, list edits, apply edit, cached preview (all under 120 ms).

OCR output is unchanged: the same number of text blocks and the same text. Edited output is pixel-identical to the output before the changes.

---

## 2. How it was measured

**Machine:** Windows development machine, 14 logical CPU cores, Python 3.12.
**Database and storage:** local SQLite and local disk. The network delay to Neon PostgreSQL in production is not included.
**Method:** a script drove the real API through FastAPI's test client, step by step, the same way the editor uses it: upload → get document → get model → list edits → preview → 3 × (apply edit → preview) → export → download. Each processing step was also timed on its own, and profiled with `cProfile`.

**Test files:**

| File | What it is |
|---|---|
| `text.pdf` | Real 1-page text PDF (bill), 30 text blocks |
| `photo.jpg` | 1654 × 2339 px image of the same page (like a phone photo or scan), 36 text blocks |
| `scan5.pdf` | 5-page scanned PDF (image-only pages), 185 text blocks |

The "after" timings were taken with the worker processes already warmed up, as on a running server.

---

## 3. What was slow, and the fix for each

### 3.1 OCR was about twice as slow as needed

**Finding:** OCR took 5–12 s per page. The first page of each new size took about twice as long as a repeat of the same page. Text recognition was most of the time.

**Cause:** the OCR library (RapidOCR) turns off the CPU memory arena of its engine (ONNX Runtime). Without the arena, every new input shape plans its memory from scratch, and every new page size and text-line width is a new shape.

**Fix:** turn the arena on, and shrink it after every run so memory stays bounded.

| Setting | Time for a new page | Memory per worker |
|---|---|---|
| Library default (arena off) | about 12 s | about 170 MB |
| Arena on | about 5.5 s | about 900 MB (too much) |
| **Arena on + shrink after each run (chosen)** | **about 5.6 s** | **about 245 MB** |

File: `backend/app/services/ocr_service.py`

Thread-count and batch-size changes were also tested. Alone, they made little difference.

### 3.2 OCR workers fought over the CPU

**Finding:** OCR'ing the pages of a scanned PDF in parallel first made it *slower*: 60 s instead of 33 s.

**Cause:** each OCR worker used all 14 cores, so parallel workers slowed each other down. Tests also showed that more threads per worker make OCR slower, not faster:

| Configuration | Image | 5-page scan |
|---|---|---|
| 1 worker, 14 threads | 10.9 s | 50.9 s |
| 1 worker, 4 threads | 7.3 s | 33.3 s |
| 1 worker, 2 threads | 9.3 s | 30.7 s |
| 3 workers, 2 threads each | 10.5 s | 26.2 s |
| **3 workers, 4 threads each (chosen default)** | **4.6 s** | **16.0 s** |

**Fix:**
- Each OCR worker gets an even share of the CPU cores, at most 4 threads (new setting `OCR_THREADS`, 0 = automatic).
- Pages of a scanned PDF are OCR'd in parallel. One job slot is always left free for other users: with 3 slots, one document uses at most 2.
- Rendering and OCR of a scanned page run as one job, not two.

Files: `backend/app/services/ocr_service.py`, `backend/app/services/document_service.py`, `backend/app/workers/tasks.py`

### 3.3 The renderer re-read the whole page 3 times per edit

**Finding:** profiling showed 70% of render time was spent extracting the page text (`page.get_text("dict")`). It was called 3 times for every edit.

**Cause:** three helper functions each read the page text on their own. The page does not change until all edits on it are queued, so the reads were identical.

**Fix:** read the page text once per page and share it across all edits on that page.

| Edits rendered | Before | After |
|---|---|---|
| 1 | 0.73 s | 0.36 s |
| 3 | 1.67 s | 0.61 s |
| 6 | 3.06 s | 0.64 s |

File: `backend/app/services/render_service.py`

### 3.4 Every preview rebuilt and saved the whole edited PDF

**Finding:** after each edit, the preview re-rendered every edit in the whole document, saved a fully compressed PDF (about 0.4 s), opened it again, and rasterised one page. The time grew with every edit.

**Fix:**
- The preview now applies only the edits for the page on screen, in memory, and rasterises that page directly. No edited PDF is saved.
- The preview cache key now covers only that page's edits, so editing one page no longer throws away the cached previews of other pages.
- Returning a cached preview no longer loads all of the document's text blocks from the database. They are loaded only when a new preview must be drawn.

The preview uses the same edit code as export, so it still matches the download. A new test checks this pixel by pixel.

File: `backend/app/services/export_service.py`

### 3.5 Startup cost on the first jobs

**Finding:** the first job in each new worker process paid about 2.3 s to load the libraries, plus about 1.3 s to load the OCR model.

**Fix:** worker processes start and load the OCR model when the server starts, in the background (new setting `PREWARM_WORKERS`, on by default). The server answers health checks while this runs.

Files: `backend/app/core/jobs.py`, `backend/app/main.py`

### 3.6 Image rendering looped over pixels in plain Python

**Finding:** edited image previews took 0.65–0.9 s. Profiling showed most of the time in five helper functions that read and write pixels one at a time in plain Python. These functions find the ink area, split text into characters, erase old text and sample colours. One of them also converted the whole image to 64-bit numbers on every edit (about 93 MB each time), when it only needed a small band around the edit. The rest was saving the preview as PNG, even for JPEG uploads.

**Fix:**
- Rewrote the five pixel loops with numpy, keeping the same arithmetic. Output is pixel-identical, checked on 1, 3 and 6 edits, saved as PNG and as JPEG.
- The erase step now works only on the edited area plus 8 rows above and below.
- JPEG uploads get a JPEG live preview (quality 95, as export uses). The unedited preview of a JPEG upload was already JPEG.
- Images with no transparency are saved without an alpha channel: same pixels, slightly faster, slightly smaller.

| Image render (photo, 1654 × 2339 px) | Before | After |
|---|---|---|
| 1 edit, saved as JPEG | 431 ms | 193 ms |
| 3 edits, saved as JPEG | 407 ms | 176 ms |
| 6 edits, saved as JPEG | 938 ms | 243 ms |
| 6 edits, saved as PNG | 1139 ms | 358 ms |

A faster PNG compression level was tested and rejected. It saved about 160 ms but made each preview about 57% larger, which costs more than that on a slow network.

File: `backend/app/services/render_service.py`, `backend/app/services/export_service.py`

### 3.7 Every SQL statement was logged

**Finding:** the database engine logged every SQL statement whenever `DEBUG=true`, which is the default and is also set for the cloud setup.

**Fix:** SQL logging now has its own setting, `SQL_ECHO`, off by default.

Files: `backend/app/core/config.py`, `backend/app/core/database.py`

---

## 4. New settings

All are optional environment variables. Defaults are listed in `backend/.env.example`.

| Setting | Default | Meaning |
|---|---|---|
| `OCR_THREADS` | `0` | CPU threads per OCR worker. 0 = share the cores evenly between workers, at most 4 each |
| `PREWARM_WORKERS` | `true` | Start worker processes and load the OCR model at server start |
| `SQL_ECHO` | `false` | Log every SQL statement (debugging only) |

Related existing settings: `MAX_CONCURRENT_JOBS` (default 3) and `JOB_QUEUE_TIMEOUT_SECONDS` (default 120).

---

## 5. Deployment: Render free tier

Render's free tier has about 0.1 CPU and 512 MB of memory. Each warmed-up OCR worker uses about 250 MB, so three workers would not fit.

Set these environment variables on Render:

```text
MAX_CONCURRENT_JOBS=1
OCR_THREADS=1
```

On the free tier, OCR will still be much slower than the timings in this report, because the hardware is the limit. For OCR to feel fast in production, the backend needs a paid instance of at least about 1 CPU and 2 GB of memory.

---

## 6. Verification

- Backend tests: 28 pass, including the existing image rendering tests. The one failure, `test_pdf_replace_keeps_arial_bold.py`, was failing before these changes. It depends on a sample `dummy.pdf` in the local `backend/storage/originals` folder, which the retention cleanup deletes. That sample should move into the `tests` folder.
- New test `tests/test_preview_matches_export.py`: the single-page editor preview is pixel-identical to the same page of the exported file, on a 2-page PDF.
- Renderer output before and after the change was compared pixel by pixel and is identical, for PDFs and for images (1, 3 and 6 edits, PNG and JPEG).
- OCR results were compared for every configuration in section 3: the same text and the same number of blocks.

---

## 7. Risks and remaining work

- **OCR speed-up depends on library internals.** It relies on how `rapidocr-onnxruntime` 1.4.4 (pinned in `requirements.txt`) creates its engine sessions. If the library is upgraded and that changes, OCR keeps working but loses the speed-up. Re-check when upgrading.
- **Memory per worker.** About 245 MB per warmed-up OCR worker (was about 170 MB). Set `MAX_CONCURRENT_JOBS` to fit the server's memory.
- **Fairness on large scans.** A large scanned PDF can use all but one job slot until it finishes. Other users share the remaining slot.
- **PNG previews still pay for compression.** About 0.15–0.25 s of a PNG image preview is PNG saving. JPEG uploads avoid this.
- **Glyph set rebuilt per render.** Image renders rebuild the page's character shapes each time (about 0.14 s). This could be cached per document if needed.
- **Database network delay not measured.** Tests used local SQLite. On Neon, each query adds network delay, so steps with several queries will take longer in production.
