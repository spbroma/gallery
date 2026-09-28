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
    """Create H+H+H or V+H states while introducing one new photo per state."""
    ordered = list(photos)
    rng.shuffle(ordered)
    landscapes = [photo for photo in ordered if not is_portrait(photo)]
    if len(landscapes) < 3:
        raise ValueError("At least three horizontal photos are required")

    current_landscapes = landscapes[:3]
    initial_ids = {id(photo) for photo in current_landscapes}
    pending = [photo for photo in ordered if id(photo) not in initial_ids]
    seen_landscapes = list(current_landscapes)
    states: list[dict[str, Any]] = [{"layout": "landscape", "photos": list(current_landscapes)}]
    layout = "landscape"
    current_portrait: dict[str, Any] | None = None
    current_horizontal = current_landscapes[0]
    portrait_first = True
    horizontal_until_landscape = 0
    slot_cycle: list[int] = []

    for photo in pending:
        if is_portrait(photo):
            current_portrait = photo
            if layout == "landscape":
                current_horizontal = rng.choice(current_landscapes)
                portrait_first = bool(rng.randrange(2))
            layout = "mixed"
            horizontal_until_landscape = rng.randint(1, 3)
        elif layout == "mixed" and current_portrait is not None:
            current_horizontal = photo
            seen_landscapes.append(photo)
            horizontal_until_landscape -= 1
            if horizontal_until_landscape <= 0:
                previous = [item for item in seen_landscapes[:-1] if item is not photo]
                companions = rng.sample(previous, 2)
                current_landscapes = [photo, *companions]
                rng.shuffle(current_landscapes)
                layout = "landscape"
                slot_cycle = []
        else:
            seen_landscapes.append(photo)
            if not slot_cycle:
                slot_cycle = list(range(3))
                rng.shuffle(slot_cycle)
            current_landscapes[slot_cycle.pop()] = photo

        if layout == "mixed" and current_portrait is not None:
            states.append({
                "layout": "mixed", "photos": [current_portrait, current_horizontal],
                "portraitFirst": portrait_first,
            })
        else:
            states.append({"layout": "landscape", "photos": list(current_landscapes)})

    return states


def local_photo_path(photo: dict[str, Any], asset_root: Path) -> Path:
    source = str(photo.get("src", ""))
    if source.startswith(("http://", "https://")):
        raise ValueError(f"Remote photo URL is not supported: {source}")
    path = (asset_root / source.lstrip("/")).resolve()
    path.relative_to(asset_root.resolve())
    return path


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
    parser.add_argument("--manifest", default="public/data/gallery.json")
    parser.add_argument("--asset-root", default="public")
    parser.add_argument("--output", default="outputs/gallery-mosaic.mp4")
    parser.add_argument("--changes-per-second", type=float, default=5)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--width", type=int, default=1080)
    parser.add_argument("--height", type=int, default=1920)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--limit", type=int, help="Use a random subset of N photos for a preview")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    manifest_path = (PROJECT_ROOT / args.manifest).resolve()
    asset_root = (PROJECT_ROOT / args.asset_root).resolve()
    output = (PROJECT_ROOT / args.output).resolve()
    photos = json.loads(manifest_path.read_text(encoding="utf-8")).get("photos", [])
    seed = args.seed if args.seed is not None else secrets.randbits(63)
    if args.limit:
        photos = random.Random(seed).sample(photos, min(args.limit, len(photos)))
    frames = len(build_timeline(photos, random.Random(seed)))
    duration = frames / args.changes_per_second if frames else 0
    portraits = sum(is_portrait(photo) for photo in photos)
    print(f"Photos: {len(photos)} ({portraits} vertical) | changes: {args.changes_per_second:g}/s | duration: {duration:.1f}s | seed: {seed}")
    if args.dry_run:
        return

    rendered_frames, rendered_duration = render_video(
        photos, asset_root, output, width=args.width, height=args.height,
        changes_per_second=args.changes_per_second, fps=args.fps, seed=seed,
    )
    print(f"Rendered {rendered_frames} mosaic states ({rendered_duration:.1f}s) → {output}")


if __name__ == "__main__":
    main()
