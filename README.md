# File Converter

A GNOME app that converts files, also from the right-click menu of Files. It puts
one simple window in front of the programs most people already trust for this.

## What it does

- **Right-click › Convert To**: the usual formats, one click away. Makes a new file
  beside the original, in balanced quality. Nothing is ever overwritten
- **More…** opens the window, with every format, quality, output and option
- The menu only offers what every selected file can become: a video and a song can
  both become MP3
- **Info buttons** explain each format, and what changes for *these* files: what is
  lost, what is kept, and what to watch out for, such as transparency in a JPG
- **Output**: new files, replacing the originals, or one archive (ZIP, 7z, tar.gz).
  Replaced originals move to the Trash, and only after the new file was checked
- Videos are only compressed again when they have to be: MKV to MP4 is usually a
  quick copy without any loss

| Files | To | Made with |
|---|---|---|
| Video | MP4, MKV, WebM, MOV, GIF, AVI, WMV, TS, OGV, or only the sound | FFmpeg |
| Audio | MP3, FLAC, WAV, M4A, Opus, OGG, AIFF, WMA, AC3 | FFmpeg |
| Images | JPG, PNG, WebP, PDF, AVIF, HEIC, JXL, TIFF, BMP, ICO, GIF | ImageMagick, librsvg, img2pdf |
| Images | SVG, redrawn as shapes | VTracer |
| Documents: Word, ODT, RTF | each other, PDF, Markdown, HTML, text, EPUB | ONLYOFFICE, Pandoc |
| Markdown, HTML, text | PDF, Word, ODT, RTF, EPUB, HTML | Pandoc, WeasyPrint |
| Spreadsheets: Excel, ODS, CSV, TSV | each other, PDF, HTML | ONLYOFFICE |
| Presentations: PowerPoint, ODP | each other, PDF, JPG, PNG | ONLYOFFICE, Apache POI, Poppler |
| PDF | Word, ODT, Markdown, text, HTML, JPG, PNG, SVG, EPUB | pdf2docx, Poppler, Calibre |
| Ebooks: EPUB, MOBI, AZW3, FB2 | each other, PDF, Word, text | Calibre |
| Drawings: Illustrator, EPS, CorelDRAW, Visio, Publisher, DWG, DXF, ODG, EMF, WMF | PDF, PNG, SVG, JPG, ODG, and DWG to DXF | libvisio, libcdr, libmspub, ezdxf, LibreDWG, Ghostscript, WeasyPrint |
| Fonts: TTF, OTF, WOFF, WOFF2 | each other | fontTools |
| 3D models: STL, OBJ, GLB, glTF, PLY, DAE, 3MF, FBX | each other | Assimp |
| Archives: ZIP, 7z, tar, RAR (only opened) | ZIP, 7z, tar.gz, tar.xz, tar.zst, tar.bz2 | libarchive, 7-Zip |
| Data: JSON, YAML, TOML, XML, CSV | each other | |

Also opened: camera RAW photos (Canon, Nikon, Sony, Fuji, Olympus, Panasonic, DNG),
Photoshop files (also made), Apple Pages, Numbers and Keynote, and XPS.

Several pages or sheets that become pictures or CSV files go into a folder.

**Combine**: several images can become one PDF, Word or ODT document, with a page for
each. The switch is under *More Options*; drag the files into order.

**Extract Text (OCR)…**, in the same menu, reads pictures and scanned PDFs in Italian and
English, into a text file or a PDF with text to select and search.

## Good to know

- MP4 uses H.264, which plays everywhere. H.265 and AV1 are under *More Options*
- With an NVIDIA card, *More Options* has a switch to encode on it: much faster, but
  larger files
- PDFs only store where each letter goes, so PDF to Word is a guess. Scans have no text
  to convert: use *Extract Text (OCR)…* for those
- Formats that their makers keep secret (CorelDRAW, Visio, Publisher, DWG, Apple's) are
  read by reverse-engineered tools, so check the result
- Office files are converted by ONLYOFFICE's own converter, without its window. It
  can't write the oldest formats: DOC files hold rich text, which every
  Word opens, and PPT files lose notes and animations, with charts as pictures
- Presentations of PowerPoint 95 and older can't be opened
- Dates and numbers in spreadsheets look the way your country writes them (`LC_TIME`)
- Wide spreadsheets are shrunk to the width of the page. *More Options* has a switch
- Files protected by a password or by a shop's copy protection are refused
- Web pages load their pictures while they are converted, as in a browser
- Metadata is kept where the new format can hold it. *Remove Metadata* leaves out
  location, camera, author, dates and cover art. Color profiles stay, or colors
  could change

## Install (NixOS flake)

```nix
# flake.nix
inputs.file-converter = {
  url = "github:KaleniG/file-converter";
  inputs.nixpkgs.follows = "nixpkgs";
};

# a NixOS module
{ inputs, ... }: {
  imports = [ inputs.file-converter.nixosModules.default ];
  programs.file-converter = {
    enable = true;
    # The largest programs it uses, all on by default. What needs them disappears
    # from the app when they are off.
    # onlyoffice.enable = false;       # 1.6 GB: office files. Nothing if ONLYOFFICE is installed anyway
    # calibre.enable = false;          # 0.3 GB: ebooks
    # pdf2docx.enable = false;         # 1.4 GB: PDF to Word
    # ocr.enable = false;              # 0.2 GB: Extract Text
  };
}
```

They only work inside File Converter: they get no launchers and don't open any files.
ONLYOFFICE needs an x86-64 processor. Elsewhere, office files are left out.

Then restart Files with `nautilus -q`.

## Command line

```sh
file-converter photo.png video.mkv          # opens the window
file-converter --quick webp photo.png       # converts right away
```

## Development

```sh
nix build            # the package
nix flake check      # the tests, which convert files made on the spot, and pyflakes
nix develop          # a shell with the dependencies
```

- `formats.py`: every format, and what can become what. Start here to add one
- `routes.py`: which programs turn one kind of document into another
- `media.py`, `images.py`, `documents.py`, `fonts.py`, `data.py`: the converters. `media.plan()` decides, and the info
  buttons describe that same plan
- `office.py` runs ONLYOFFICE's converter. `sheets.py` (with `xlsx.py` and `cellformat.py`) writes CSV and web pages and
  sets up the pages of spreadsheets; `slides.py` and `ppt/SavePpt.java` write PPT
- `odg.py` (with `customshape.py` and `paths.py`) draws OpenDocument drawings, `drawings.py` makes them and reads
  metafiles, `cad.py` draws DXF
- `info.py`: the explanations
- `combine.py`, `ocr.py`: images into one document, and reading text
- `batch.py`: puts results where they belong
- `data/nautilus.py`: the menu in Files

## License

MIT. The programs it uses are separate projects with their own licenses.
