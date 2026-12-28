#!/usr/bin/env python3
"""sort_photos.py — Sort scanned photos into date-based folders by parsing filenames."""

import re
import shutil
import argparse
from pathlib import Path

# Ordered from most specific to least
DATE_PATTERNS = [
    # 1985-06-12, 1985_06_12, 1985.06.12
    (r'(\d{4})[-_.](\d{2})[-_.](\d{2})', 'ymd'),
    # 19850612 (8-digit compact)
    (r'(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)', 'ymd'),
    # 1985-06, 1985_06, 1985.06
    (r'(\d{4})[-_.](\d{2})(?!\d)', 'ym'),
    # bare year
    (r'(?<!\d)((?:18|19|20)\d{2})(?!\d)', 'y'),
]

MONTH_NAMES = {
    'january': 1, 'jan': 1,
    'february': 2, 'feb': 2,
    'march': 3, 'mar': 3,
    'april': 4, 'apr': 4,
    'may': 5,
    'june': 6, 'jun': 6,
    'july': 7, 'jul': 7,
    'august': 8, 'aug': 8,
    'september': 9, 'sep': 9, 'sept': 9,
    'october': 10, 'oct': 10,
    'november': 11, 'nov': 11,
    'december': 12, 'dec': 12,
}

IMAGE_EXTENSIONS = {
    '.jpg', '.jpeg', '.png', '.tif', '.tiff',
    '.bmp', '.gif', '.heic', '.webp', '.raw', '.cr2', '.nef',
}


def parse_date_from_filename(name: str):
    """Return (year, month, day) with None for unknown parts."""
    stem = Path(name).stem

    # Named month: "June 1985", "1985-June", "1985_jun", etc.
    for month_name, month_num in MONTH_NAMES.items():
        m = re.search(
            rf'(?i)(?:((?:18|19|20)\d{{2}})[_\-.\s]*{month_name}|{month_name}[_\-.\s]*((?:18|19|20)\d{{2}}))',
            stem,
        )
        if m:
            year = int(m.group(1) or m.group(2))
            return year, month_num, None

    # Numeric patterns
    for pattern, fmt in DATE_PATTERNS:
        m = re.search(pattern, stem)
        if not m:
            continue
        if fmt == 'ymd':
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return y, mo, d
        elif fmt == 'ym':
            y, mo = int(m.group(1)), int(m.group(2))
            if 1 <= mo <= 12:
                return y, mo, None
        elif fmt == 'y':
            return int(m.group(1)), None, None

    return None, None, None


def dest_folder(base: Path, year, month, day, depth: str) -> Path:
    if depth == 'year' or month is None:
        return base / str(year)
    if depth == 'month' or day is None:
        return base / str(year) / f'{month:02d}'
    return base / str(year) / f'{month:02d}' / f'{day:02d}'


def unique_dest(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    counter = 1
    while True:
        candidate = path.parent / f'{stem}_{counter}{suffix}'
        if not candidate.exists():
            return candidate
        counter += 1


def main():
    parser = argparse.ArgumentParser(
        description='Sort scanned photos into date-based folders using filename parsing.',
    )
    parser.add_argument('input', help='Source folder containing photos')
    parser.add_argument('output', help='Destination folder for sorted photos')
    parser.add_argument(
        '--depth', choices=['year', 'month', 'day'], default='month',
        help='Folder depth (default: month)',
    )
    parser.add_argument('--move', action='store_true', help='Move files instead of copying')
    parser.add_argument('--recursive', action='store_true', help='Scan input folder recursively')
    parser.add_argument('--dry-run', action='store_true', help='Preview without making changes')
    parser.add_argument(
        '--unsorted', default='unsorted',
        help='Subfolder name for files with no detectable date (default: unsorted)',
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)

    if not input_path.is_dir():
        print(f'Error: input folder not found: {input_path}')
        return 1

    glob_pattern = '**/*' if args.recursive else '*'
    files = sorted(
        f for f in input_path.glob(glob_pattern)
        if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS
    )

    if not files:
        print('No image files found.')
        return 0

    action_label = 'MOVE' if args.move else 'COPY'
    counts = {'sorted': 0, 'unsorted': 0, 'skipped': 0}

    for f in files:
        year, month, day = parse_date_from_filename(f.name)

        if year is None:
            dest_dir = output_path / args.unsorted
            counts['unsorted'] += 1
        else:
            dest_dir = dest_folder(output_path, year, month, day, args.depth)
            counts['sorted'] += 1

        dest = unique_dest(dest_dir / f.name)
        rel_dest = dest_dir.relative_to(output_path)

        print(f'{action_label}: {f.name}  ->  {rel_dest}/')

        if not args.dry_run:
            dest_dir.mkdir(parents=True, exist_ok=True)
            if args.move:
                shutil.move(str(f), dest)
            else:
                shutil.copy2(f, dest)

    print()
    if args.dry_run:
        print(f'Dry run — no files changed.')
    else:
        verb = 'Moved' if args.move else 'Copied'
        print(f'{verb} {counts["sorted"]} file(s).')

    if counts['unsorted']:
        print(f'{counts["unsorted"]} file(s) had no detectable date -> {args.unsorted}/')

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
