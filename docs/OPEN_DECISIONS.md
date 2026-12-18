# Open decisions (from BRD §30)

Status key: **Decided** · **Default** (working value, confirm before production) · **Later** (deferred to a future phase) · **Explore** (needs research and a follow-up discussion)

1. Maximum upload file size — **Default: 20 MB**
2. Maximum PDF page count — **Default: 50**
3. Supported image formats — **Decided:** PNG and JPG/JPEG only. No other image formats.
4. Output image format matches input — **Decided:** yes. When an image is downloaded as an image, it keeps its input format (PNG → PNG, JPG/JPEG → JPG/JPEG).
5. Image input exported as PDF — **Decided:** yes. For image input the user chooses at download: as an image (same format as input) or as a PDF.
6. Document retention period — **Decided:** delete after the download is fully sent. If there is no download, a cleanup every 30 minutes removes only documents with no activity for 30 minutes. A document open in the editor is kept for as long as it stays open. See BRD §23.
7. Login — **Later:** login will be required, using Google sign-in and Microsoft (Outlook) sign-in. Not part of the MVP.
8. Anonymous/free editing — **Decided:** allowed for now. This changes when login (item 7) is implemented.
9. OCR engine selection (Tesseract / cloud / other — license review required) — **Explore:** to be discussed later.
10. Exact font matching strategy — **Explore:** approach not yet known; needs research.
11. Table/cell editing — **Later:** Phase 2. Not part of Phase 1 (MVP).
12. Handwritten text — **Decided for MVP:** not supported. **Explore:** to be supported in future; needs research.
13. Supported languages — **Decided:** English and Indian languages. Tamil is required for the MVP. Other Indian languages to be added later.
14. Original-vs-edited comparison — **Decided:** not needed.
15. Edit history visible to users — **Default: MVP UI shows history**
16. Corrected-document watermark/label — **Decided for MVP:** not needed. **Later:** future implementation.
17. Backend hosting (initial free deployment) — **Decided:** Render free tier (`https://editor-pdf-api.onrender.com`). Frontend is on Firebase Hosting (Spark plan).
18. PostgreSQL hosting — **Decided:** Neon (free tier).
19. Maximum concurrent processing jobs — **Decided:** 3 for now. Must be configurable so the limit can be raised. A processing job is heavy server work for one document: text extraction, OCR, page rendering or export. At most 3 run at the same time; further jobs wait in a queue until one finishes.
20. AI/conversational editing login/quota — **Later:** login and quota are required for AI editing. Not implemented now (Phase 2).

## Follow-up discussions

### 1. OCR engine selection (item 9)

OCR reads the text out of images and scanned PDFs so it can be selected and edited. Tamil support is required (item 13).

Options to compare (check current pricing, licenses and language lists before choosing):

| Option | Type | Notes |
|---|---|---|
| Tesseract | Open source, runs on our server | Free; has Tamil language data. Uses server CPU and memory. |
| PaddleOCR / EasyOCR | Open source, runs on our server | Free; Tamil models available. Heavier on memory than Tesseract. |
| Google Cloud Vision | Cloud service | Supports Tamil and handwriting. Free monthly allowance, then paid per page. Documents leave our server. |
| Azure AI Vision (Read) | Cloud service | Supports handwriting; confirm Tamil support. Free allowance, then paid. Documents leave our server. |

Questions to answer:
- How accurate is each option on real Tamil and English sample documents?
- Is it acceptable to send user documents to a cloud service (privacy)?
- What is the monthly cost at the expected number of pages?
- Can it run within the Render free tier's memory and CPU, or does it need a paid plan?
- Does the license allow commercial use?

### 2. Font matching strategy (item 10)

When text is edited, the new text should look like the original: same font, size, weight and colour.

Questions to answer:
- PDFs with embedded fonts: can we reuse the embedded font? Embedded fonts are often subsets that contain only the characters already used, so new characters may be missing.
- When the original font is missing or incomplete, which fallback fonts do we use? (For Tamil, for example, Noto Sans Tamil, which is free to use.)
- Images: how do we estimate font, size and colour from the pixels?
- Do fallback fonts have licenses that allow embedding them in exported files?

### 3. Handwritten text support (item 12)

Not supported in the MVP. To be added in future.

Questions to answer:
- Which OCR option reads handwriting well, including Tamil handwriting? (Tesseract is weak on handwriting; cloud services are stronger.)
- After an edit, should the new text imitate the handwriting, or use a normal font?
- Which kinds of documents are expected to contain handwriting (forms, signatures, notes)?

### 4. Defaults to confirm before production

- Maximum upload size: 20 MB (item 1)
- Maximum PDF pages: 50 (item 2)
- Edit history shown in the MVP UI (item 15)
