# Memories — Offline Snapchat Memories Archive

A personal, local photo and video library for Snapchat Memories exported from your own account. It runs in a browser on your Mac, reads media from a local folder or external drive, and stores its index and library state locally. No Snapchat login credentials, cloud image-processing service, hosted backend, or subscription are required. This is an independent project; it is not affiliated with Snapchat or Snap Inc.

## Features

| Feature | Description |
|---|---|
| Timeline | Browse by month, year, date range and media type; open full-resolution photos and play videos. |
| On This Day | Find memories from the same calendar date in previous years. |
| Favorites and albums | Organize and revisit memories without copying full-resolution media. |
| Selection and export | Select multiple memories, add them to albums, and write ZIP exports to the local drive. |
| Recently Deleted | Reversibly hide memories. Permanent deletion requires an explicit confirmation and affects only the active media copy. |
| Incremental import | Add finished JPG/JPEG or MP4/MOV files to the library or numbered folders; scan for new files without rebuilding the existing collection. |
| Duplicate review | Flag newly imported files that are byte-for-byte identical to indexed media. No automatic deletions. |
| OCR search | Find recognized words in photos, captions, signs and sampled video frames using Apple Vision. |
| AI label search | Search locally generated image-classification labels for objects and scenes. Not a general semantic text-to-image model. |
| Location search | Use existing GPS metadata and offline approximate place-name matching. |
| Offline map | View clustered memory locations, pan and zoom, and see state/province boundaries and city labels as the map zooms in. |

## Requirements

- macOS for the complete experience, particularly Apple Vision and the Finder launcher.
- Python **3.11 or newer**.
- ExifTool (metadata), FFmpeg (video/overlay processing and thumbnails), and Pillow (photo processing).
- Apple Command Line Tools for the optional Vision analysis.
- Enough storage for source ZIPs, the processed media, thumbnails, and any ZIP exports you create.
- Initial internet access for dependencies, Snapchat downloads, optional public map data and cloning this repository. Browsing and analysis are local afterward.

On a Mac with [Homebrew](https://brew.sh/):

```bash
brew install python exiftool ffmpeg
xcode-select --install
```

Skip `xcode-select --install` if the tools are already installed. If you only want basic browsing, Vision and geographic data are optional.

## 1. Request your Snapchat Memories

1. Go to [accounts.snapchat.com](https://accounts.snapchat.com/) and sign in to your own account.
2. Open **My Data**.
3. Turn on **Export your Memories** and choose **Request Only Memories**.
4. Choose **All Time** (or the date range you want).
5. Confirm your email address and submit.
6. When Snapchat emails you that the export is ready, download **all** ZIP parts before their links expire.

Official instructions: [How do I download my data from Snapchat?](https://help.snapchat.com/hc/en-us/articles/7012305371156-How-do-I-download-my-data-from-Snapchat)

Create a folder on your external drive, for example `Snapchat_Memories`, and put all ZIP files into `Original_Exports`. Keep this folder as your raw backup.

**Export formats vary.** The optional preparation utility below expects newer ZIP exports that contain actual files in `memories/`, commonly `*-main.jpg`, `*-main.mp4`, and `*-overlay.png`, plus a `memories_history.json` metadata file. If your ZIP contains only download links, follow the official export instructions or use a compatible downloader first. The web app can also browse any already-prepared supported media files.

## 2. Set up the app on the same drive

Clone this code repository into a folder named `memories_app` next to the original exports. Replace `<repository-url>` with the URL shown by GitHub's Code button.

```bash
cd "/Volumes/YOUR_DRIVE/Snapchat_Memories"
git clone <repository-url> memories_app
cd memories_app

python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Alternatively, download the repository ZIP from GitHub, extract its code, and rename the extracted folder to `memories_app`.

Your folders should eventually look like:

```text
Snapchat_Memories/
  Original_Exports/             # original Snapchat ZIP files
  final_memories/               # prepared photos/videos
  final_memories_2/             # optional future imports
  memories_app/                 # this repository
    index.html
    styles.css
    app.js
    map.js
    server.py
    Launch_Memories.command
    scripts/
    data/                       # generated private index and SQLite database
    thumbnails/                 # generated previews
    maps/                       # public geography (optional)
    exports/                    # user-generated ZIPs
```

## 3. Prepare your media

If your photos and videos already have the original dates and any desired captions applied, place them directly in the flat `final_memories/` folder, then skip to Step 4.

Otherwise, run the included optional utility from inside `memories_app`:

```bash
caffeinate -i python scripts/prepare_snapchat_export.py ../Original_Exports ../final_memories
```

It reads every ZIP part without modifying them, copies main photos and videos, combines matching PNG overlays, and writes capture dates and confirmed GPS coordinates with ExifTool. It keeps the original ZIPs unchanged. It generates a private `preparation_report.json` in the destination with media counts, ambiguous/unmatched timestamps and overlay failures. A corrupt overlay falls back to the original main media. JPGs and overlaid videos are re-encoded; use `--no-overlays` if you prefer the uncombined main files.

The output folder must be new or empty. **Do not point the utility at an existing media collection.** Never delete original exports before verifying your backup.

The utility matches the ZIP timestamp and media type against the exported metadata using a two-second tolerance. ZIP timestamps can be local time. If needed, specify an IANA time zone that matches the ZIP timestamps:

```bash
python scripts/prepare_snapchat_export.py ../Original_Exports ../final_memories --zip-timezone America/New_York
```

GPS is only applied when matching records agree. When timestamps don't match, the tool preserves the ZIP timestamp and skips unconfirmed GPS rather than inventing metadata. Compare the report to the Snapchat app's count and resolve any important discrepancies. The current export format and the exact number of media files can vary.

## 4. Generate the initial index and thumbnails

From `memories_app` with the virtual environment activated:

```bash
caffeinate -i python scripts/build_index.py
```

The script reads your prepared media with ExifTool, produces thumbnails, and creates a private searchable index. It never modifies the media. You can add `--index-only` if you want to start browsing without waiting for thumbnails.

## 5. Launch the app

```bash
python3 server.py --open
```

Or make the launcher executable and double-click it in Finder:

```bash
chmod +x Launch_Memories.command
open Launch_Memories.command
```

The app opens at **http://127.0.0.1:8765/**. The server listens only on your computer's loopback address and serves only the intended app files, indexed media, and map assets. It is not a public website.

Keep Terminal open while browsing. Press **Control+C** before safely ejecting the external drive. The HTML file provides a basic read-only snapshot if opened directly; use the local server for current library state, albums, deletion, exports, imports and advanced search.

## 6. Enable OCR and image search (optional)

In **Manage library**, select **Test 3 memories**. The first run compiles a small Swift helper using your Mac's Command Line Tools.

If the test succeeds, choose **Index unprocessed memories**. The helper uses Apple's Vision OCR and image-classification requests locally. Videos are analyzed at up to three sample frames. Results may be incomplete, especially for small text, unusual objects or content outside those frames. Indexing can take an hour or longer depending on machine and library size. Progress is stored in SQLite, and runs can resume. Nothing is uploaded.

Choose **OCR text**, **AI labels**, **Locations**, **Dates & media**, or **All search** in the search box. Image classification is label-based rather than unrestricted natural-language search.

## 7. Enable offline locations (optional)

Download public Natural Earth geography once:

```bash
bash scripts/install_maps.sh
bash scripts/install_map_detail.sh
```

In **Manage library → Offline location search**, click **Index locations**. Use **Locations** to browse GPS clusters, click markers, zoom in to see state/province boundaries and city labels, or search approximate place names. The maps work offline, do not send personal coordinates anywhere, and do not provide street-level detail. Place names and boundaries are approximate.

## 8. Add future memories and organize

- Prepare each additional Snapchat export in another folder such as `final_memories_2` or `final_memories_3`.
- Place the folders next to `memories_app`, not inside the Git repository.
- Open **Manage library → Scan for new memories**.
- Review flagged exact-content duplicates. New files with modified metadata or similar-looking images may not be exact matches.
- Run the optional Vision and location indexing again for new files.
- Select memories and create albums or export ZIPs, which are written in `memories_app/exports`.

The app does not automatically detect new Snapchat ZIPs or merge them into the currently running library; use the preparation utility and explicit scan.

## Data safety and privacy

- Keep original Snapchat ZIPs plus an independent backup on another drive or storage service you trust.
- `data/library.sqlite3` contains album membership, favorites, deletion state, OCR text, labels, GPS place names, and imported records. Back it up while the server is stopped. `data/library.js`, thumbnails, reports and exported ZIPs also contain private information.
- Recently Deleted is a reversible database state. Files remain on disk until you explicitly type `DELETE` for an individual memory. Permanent deletion removes that file from the active archive, not from the raw Snapchat ZIPs or other backups.
- The repository is source code only. Its `.gitignore` excludes generated private data. Never force-add private assets or create a repository in the parent folder that contains the actual memories. Review `git status` and `git ls-files` before pushing.
- No authentication or public hosting is implemented. Do not expose the local server to the internet or bind it to a network interface.

## Project layout

| File | Purpose |
|---|---|
| `index.html`, `styles.css`, `app.js` | Browser UI and gallery management |
| `map.js` | Offline canvas map and progressive labels |
| `server.py` | Local HTTP server, SQLite state, imports, exports, indexing and mutation endpoints |
| `scripts/build_index.py` | Initial media indexing and thumbnail generation |
| `scripts/prepare_snapchat_export.py` | Optional ZIP-to-media preparation utility |
| `scripts/vision_index.swift` | On-device OCR and visual classification |
| `scripts/install_maps.sh`, `scripts/install_map_detail.sh` | Download and simplify public geography |
| `Launch_Memories.command` | Finder launcher for the local server |

## Credits and limitations

The workflow was inspired by [ManuelPuchner's Snapchat Memories Downloader](https://github.com/ManuelPuchner/snapchat-memories-downloader/). This repository contains the separate local archive app and preparation code, not Snapchat's application or its assets.

- [Snapchat Support](https://help.snapchat.com/hc/en-us/articles/7012305371156-How-do-I-download-my-data-from-Snapchat) — official export instructions.
- [ExifTool](https://exiftool.org/), [FFmpeg](https://ffmpeg.org/), and [Pillow](https://python-pillow.org/) — media processing.
- [Apple Vision](https://developer.apple.com/documentation/vision) — local text recognition and classifications.
- [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) — public-domain geographic data.

The original gallery and management workflows were tested locally; the optional Vision helper depends on the user's macOS environment and must pass the three-memory test there. Export formats can change, OCR and classifications can miss content, and the application cannot prove that Snapchat exported every original memory. Preserve and verify your source exports.
