# Photo Renamer — Claude Instructions

## Skill: Generate name suggestions for a folder

**Trigger phrase:** "Generate name suggestions for: [folder path]"

When the user says this, follow these steps exactly:

### 1. List the folder
Run `ls "[folder]"` (or Glob) to get all filenames. Note which ones have generic scanner names (PD_XXXX, IMG_XXXX, DSC_XXXX, etc.) — those are the priority. Also process any already-named files if present.

### 2. Read ALL images in parallel batches of 4
Use the Read tool on every image file. Do batches of 4 at a time in parallel. Do not skip any file — even backs of photos and label cards matter for context.

### 3. Classify each file as you go
- **Photo** — actual photograph
- **Label card** — scanned index card or paper with handwritten/typed text (date, location, names)
- **Back of photo** — reverse side of a print (handwriting, stamps, developer info)
- **Newspaper/document clipping** — scanned paper clipping
- **Blank** — empty or nearly empty scan

### 4. Build the suggested filename stem for each file
Format rules:
- Photos: `YYYY-MM-DD_description_people` or `YYYY_description` or `YYYY-MM_description`
- Label cards: `label_YYYY_topic` or `label_YYYY-MM_topic`
- Photo backs: `back_YYYY-MM-DD_topic` or `back_topic`
- Clippings: `clipping_topic`
- Blank/unknown: `blank_card` or `unknown`

Use underscores, no spaces. Keep names concise but descriptive.
Read label cards carefully — they often give the exact date, location, and people for nearby photos.
Pair label cards with their adjacent photos (sequential scan numbers) to get accurate dates and names.

### 5. Write _suggestions.json to the folder
File format — keys are the FILENAME (with extension), values are the suggested STEM (no extension):
```json
{
  "PD_0001.JPG": "1937_Jimmy_baby_wicker_basket_porch",
  "PD_0002.JPG": "label_1937-08_Enchanted_Rock",
  ...
}
```
Write this file to the same folder as the images.

### 6. Tell the user
Say: "Done — `_suggestions.json` written with N suggestions. Go back to the rename script, press Enter, and the review window will open with names pre-filled."

---

## Family context (Fundling family collection)
- **Jimmy Fundling** — father, born ~1936 in Galveston TX, graduated Ball High School 1955, Texas A&M ~1957, served in Texas 36th National Guard (111th Medical Battalion), retired from American Indemnity/United Fire insurance after 40 years
- **Joyce Fundling** — mother, retired preschool director, married Jimmy August 14, 1959 at First Lutheran Church Galveston
- **Pamela (Pam) Fundling** — daughter, born November 10, 1969
- **Jay Fundling** — son (married Libby)
- Grandchildren: Katherine, James, May
- Photos span ~1930s through 2000s, heavy on 1937 Texas trips and early 1970s baby Pam

## Notes on this collection
- Label cards are index cards scanned alongside prints — they give dates/locations for the following photos
- Some scans show a photo and its back label side by side in one image
- Negative scans have vivid blue/pink inverted colors
- "PD_XXXX" is the scanner's generic naming convention
- Jimmy's 1937 photos include trips to: Enchanted Rock, Westminster Encampment (near Kerrville TX), Mt. Tivy (Kerrville TX)
