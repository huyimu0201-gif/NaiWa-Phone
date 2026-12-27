# SPDX-License-Identifier: Apache-2.0
"""Extract the central video from the phone captures before illustration work."""

from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]


def video_bounds(image: Image.Image) -> tuple[int, int]:
    # A horizontal transition across the whole row survives downsampling.
    # Local icons and the scrubber do not. Exclude the system bars as well.
    height = image.height
    rows = image.convert("L").resize((1, height), Image.Resampling.BOX).tobytes()
    margin = height * 8 // 100
    middle = height // 2
    top = max(range(margin, middle), key=lambda i: rows[i] - rows[i - 1])
    end = max(range(middle, height - margin), key=lambda i: rows[i - 1] - rows[i])
    if min(rows[top] - rows[top - 1], rows[end - 1] - rows[end]) < 50:
        raise ValueError("No clear pair of video edges")
    if end - top < image.width // 2:
        raise ValueError("Unexpected video aspect ratio")
    return top + 5, end - 5  # trim JPEG ringing and antialiased transitions


def main() -> None:
    destination = ROOT / "dist" / "phase3b" / "cropped"
    destination.mkdir(parents=True, exist_ok=True)
    for index, source in enumerate(sorted((ROOT / "brand/refs").glob("*.jpg")), 1):
        with Image.open(source) as capture:
            image = ImageOps.exif_transpose(capture)
            top, end = video_bounds(image)
            frame = image.crop((3, top, image.width - 3, end))
            # On the turnaround sheet, stop at the white gutter above the captions.
            if "_283_" in source.name:
                gray = frame.convert("L")
                for y in range(gray.height * 2 // 3, gray.height * 3 // 4):
                    if gray.crop((0, y, gray.width, y + 8)).getextrema()[0] > 210:
                        frame = frame.crop((0, 0, frame.width, y + 8))
                        break
                else:
                    raise ValueError("Could not separate turnaround labels")
            frame.thumbnail((1024, 1280), Image.Resampling.LANCZOS)
            path = destination / f"naiwa-{index}.png"
            frame.save(path)
            print(f"{path.name} rows [{top}, {end}) -> {frame.size}")


if __name__ == "__main__":
    main()
