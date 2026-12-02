#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import random
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterator

from PIL import Image, ImageOps

PROJECT_ROOT = Path(__file__).resolve().parents[1]
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}


def replacement_slots(count: int, slots: int, rng: random.Random) -> Iterator[int]:
    """Randomize each cycle while keeping all screen positions moving evenly."""
    yielded = 0
    while yielded < count:
        cycle = list(range(slots))
        rng.shuffle(cycle)
        for slot in cycle:
            if yielded >= count:
                return
            yield slot
            yielded += 1


def is_portrait(photo: dict[str, Any]) -> bool:
    return int(photo.get("thumbHeight", 0)) > int(photo.get("thumbWidth", 0))


def build_timeline(photos: list[dict[str, Any]], rng: random.Random) -> list[dict[str, Any]]:
    """Create H+H+H or V+H states without ever reintroducing a removed photo."""
    ordered = list(photos)
    rng.shuffle(ordered)
    landscapes = [photo for photo in ordered if not is_portrait(photo)]
    portraits = [photo for photo in ordered if is_portrait(photo)]
    if not landscapes or (len(landscapes) < 3 and not portraits):
        raise ValueError("The folder needs either three horizontal photos or a vertical and a horizontal photo")

    if len(landscapes) < 3:
        current_portrait = portraits.pop(0)
        current_horizontal = landscapes.pop(0)
        portrait_first = bool(rng.randrange(2))
        states: list[dict[str, Any]] = [{
            "layout": "mixed", "photos": [current_portrait, current_horizontal],
            "portraitFirst": portrait_first,
        }]
        pending = [photo for photo in ordered if photo is not current_portrait and photo is not current_horizontal]
        for photo in pending:
            if is_portrait(photo):
                current_portrait = photo
            else:
                current_horizontal = photo
            states.append({
                "layout": "mixed", "photos": [current_portrait, current_horizontal],
                "portraitFirst": portrait_first,
            })
        return states

    current_landscapes = [landscapes.pop(0) for _ in range(3)]
    states = [{"layout": "landscape", "photos": list(current_landscapes)}]
    landscape_steps_before_portrait = rng.randint(2, 8)
    slot_cycle: list[int] = []

    while landscapes or portraits:
        if portraits and (landscape_steps_before_portrait <= 0 or not landscapes):
            current_horizontal = rng.choice(current_landscapes)
            current_portrait = portraits.pop(0)
            portrait_first = bool(rng.randrange(2))
            states.append({
                "layout": "mixed", "photos": [current_portrait, current_horizontal],
                "portraitFirst": portrait_first,
            })

            for _ in range(min(rng.randint(0, 2), len(portraits))):
                current_portrait = portraits.pop(0)
                states.append({
                    "layout": "mixed", "photos": [current_portrait, current_horizontal],
                    "portraitFirst": portrait_first,
                })

            for _ in range(min(rng.randint(0, 2), len(landscapes))):
                current_horizontal = landscapes.pop(0)
                states.append({
                    "layout": "mixed", "photos": [current_portrait, current_horizontal],
                    "portraitFirst": portrait_first,
                })

            if len(landscapes) >= 2:
                current_landscapes = [current_horizontal, landscapes.pop(0), landscapes.pop(0)]
                rng.shuffle(current_landscapes)
                states.append({"layout": "landscape", "photos": list(current_landscapes)})
                landscape_steps_before_portrait = rng.randint(2, 8)
                slot_cycle = []
                continue

            while portraits:
                current_portrait = portraits.pop(0)
                states.append({
                    "layout": "mixed", "photos": [current_portrait, current_horizontal],
                    "portraitFirst": portrait_first,
                })
            while landscapes:
                current_horizontal = landscapes.pop(0)
                states.append({
                    "layout": "mixed", "photos": [current_portrait, current_horizontal],
                    "portraitFirst": portrait_first,
                })
            break

        photo = landscapes.pop(0)
        if not slot_cycle:
            slot_cycle = list(range(3))
            rng.shuffle(slot_cycle)
        current_landscapes[slot_cycle.pop()] = photo
        states.append({"layout": "landscape", "photos": list(current_landscapes)})
        landscape_steps_before_portrait -= 1

    return states


def local_photo_path(photo: dict[str, Any], asset_root: Path) -> Path:
    if photo.get("sourcePath"):
        return Path(photo["sourcePath"])
    source = str(photo.get("src", ""))
    if source.startswith(("http://", "https://")):
        raise ValueError(f"Remote photo URL is not supported: {source}")
    path = (asset_root / source.lstrip("/")).resolve()
    path.relative_to(asset_root.resolve())
    return path


def photos_from_folder(source: Path, recursive: bool = False) -> list[dict[str, Any]]:
    iterator = source.rglob("*") if recursive else source.iterdir()
    paths = sorted(
        (path for path in iterator if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS),
        key=lambda path: path.name.casefold(),
    )
    photos: list[dict[str, Any]] = []
    for path in paths:
        try:
            with Image.open(path) as opened:
                width, height = ImageOps.exif_transpose(opened).size
        except (OSError, ValueError):
            print(f"Skipped unreadable image: {path}")
            continue
        photos.append({
            "id": path.stem,
            "sourcePath": str(path.resolve()),
            "thumbWidth": width,
            "thumbHeight": height,
        })
    return photos


def fitted_photo(path: Path, width: int, height: int) -> Image.Image:
    with Image.open(path) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
        image.thumbnail((width, height), Image.Resampling.LANCZOS)
        result = Image.new("RGB", (width, height), "black")
        result.paste(image, ((width - image.width) // 2, (height - image.height) // 2))
        return result


def write_frame(path: Path, state: dict[str, Any], asset_root: Path, width: int, height: int) -> None:
    canvas = Image.new("RGB", (width, height), "black")
    if state["layout"] == "landscape":
        slot_height = height // 3
        for index, photo in enumerate(state["photos"]):
            image = fitted_photo(local_photo_path(photo, asset_root), width, slot_height)
            canvas.paste(image, (0, index * slot_height))
    else:
        portrait_height = round(height * 2 / 3)
        horizontal_height = height - portrait_height
        portrait = fitted_photo(local_photo_path(state["photos"][0], asset_root), width, portrait_height)
        horizontal = fitted_photo(local_photo_path(state["photos"][1], asset_root), width, horizontal_height)
        if state["portraitFirst"]:
            canvas.paste(portrait, (0, 0))
            canvas.paste(horizontal, (0, portrait_height))
        else:
            canvas.paste(horizontal, (0, 0))
            canvas.paste(portrait, (0, horizontal_height))
    canvas.save(path, "JPEG", quality=92, optimize=True, progressive=True)


def render_video(
    photos: list[dict[str, Any]], asset_root: Path, output: Path, *, width: int,
    height: int, changes_per_second: float, fps: int, seed: int,
) -> tuple[int, float]:
    if not photos:
        raise ValueError("The gallery contains no photos")
    if changes_per_second <= 0 or fps <= 0:
        raise ValueError("Frame rate values must be positive")
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg is required to encode the video")

    rng = random.Random(seed)
    timeline = build_timeline(photos, rng)
    total_frames = len(timeline)

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="roma-gallery-video-") as temporary:
        frames = Path(temporary)
        for frame_number, state in enumerate(timeline, start=1):
            write_frame(frames / f"frame-{frame_number:06d}.jpg", state, asset_root, width, height)

        subprocess.run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
            "-framerate", f"{changes_per_second:g}",
            "-i", str(frames / "frame-%06d.jpg"),
            "-vf", "scale=in_range=pc:out_range=tv,format=yuv420p", "-r", str(fps),
            "-c:v", "libx264", "-crf", "18", "-preset", "medium",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(output),
        ], check=True)

    return total_frames, total_frames / changes_per_second


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a vertical, randomly changing photo mosaic")
    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument("--source", help="Folder containing source images")
    source_group.add_argument("--manifest", help="Gallery manifest; defaults to the project gallery")
    parser.add_argument("--asset-root", default="public")
    parser.add_argument("--recursive", action="store_true", help="Include images in child folders with --source")
    parser.add_argument("--output", help="Output MP4; relative paths are resolved from the current folder")
    speed = parser.add_mutually_exclusive_group()
    speed.add_argument("--changes-per-second", type=float)
    speed.add_argument("--step-seconds", type=float, help="Seconds between photo changes, for example 0.3")
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--width", type=int, default=1080)
    parser.add_argument("--height", type=int, default=1920)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--limit", type=int, help="Use a random subset of N photos for a preview")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    asset_root = (PROJECT_ROOT / args.asset_root).resolve()
    if args.source:
        source_value = Path(args.source).expanduser()
        source = source_value.resolve() if source_value.is_absolute() else (Path.cwd() / source_value).resolve()
        if not source.is_dir():
            parser.error(f"source folder does not exist: {source}")
        photos = photos_from_folder(source, args.recursive)
    else:
        manifest_value = Path(args.manifest).expanduser() if args.manifest else PROJECT_ROOT / "public" / "data" / "gallery.json"
        manifest_path = manifest_value.resolve() if manifest_value.is_absolute() else (Path.cwd() / manifest_value).resolve()
        photos = json.loads(manifest_path.read_text(encoding="utf-8")).get("photos", [])
    seed = args.seed if args.seed is not None else secrets.randbits(63)
    if args.changes_per_second is not None and args.changes_per_second <= 0:
        parser.error("--changes-per-second must be positive")
    if args.step_seconds is not None and args.step_seconds <= 0:
        parser.error("--step-seconds must be positive")
    changes_per_second = args.changes_per_second if args.changes_per_second is not None else (1 / args.step_seconds if args.step_seconds else 5)
    step_milliseconds = round(1000 / changes_per_second)
    default_output_folder = source if args.source else PROJECT_ROOT / "outputs"
    output_value = Path(args.output).expanduser() if args.output else default_output_folder / f"gallery-mosaic-{step_milliseconds}ms-seed-{seed}.mp4"
    output = output_value.resolve() if output_value.is_absolute() else (Path.cwd() / output_value).resolve()
    if args.limit:
        photos = random.Random(seed).sample(photos, min(args.limit, len(photos)))
    frames = len(build_timeline(photos, random.Random(seed)))
    duration = frames / changes_per_second if frames else 0
    portraits = sum(is_portrait(photo) for photo in photos)
    print(f"Photos: {len(photos)} ({portraits} vertical) | step: {1 / changes_per_second:.3g}s | duration: {duration:.1f}s | seed: {seed} | output: {output}")
    if args.dry_run:
        return

    rendered_frames, rendered_duration = render_video(
        photos, asset_root, output, width=args.width, height=args.height,
        changes_per_second=changes_per_second, fps=args.fps, seed=seed,
    )
    print(f"Rendered {rendered_frames} mosaic states ({rendered_duration:.1f}s) → {output}")


if __name__ == "__main__":
    main()
