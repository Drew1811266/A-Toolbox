"""Rebuild the original cut fixtures with Pillow and an FFmpeg H.264 encoder.

Supply the public-domain JFK speech sample described in README.md for the audio track.
"""

import argparse
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SIZE = (240, 136)
COLORS = [(24, 61, 106), (250, 198, 70), (25, 124, 105)]


def picture(scene, index, flash=False):
    image = Image.new("RGB", SIZE, COLORS[scene])
    draw = ImageDraw.Draw(image)
    x = index % 70 - 15
    if scene == 0:
        draw.ellipse((x, 38, x + 67, 105), fill=(72, 153, 218))
    elif scene == 1:
        draw.rectangle((90 + x, 23, 135 + x, 105), fill=(165, 70, 30))
    else:
        draw.polygon([(50, 103), (118 + x, 31), (196, 103)], fill=(147, 217, 185))
    draw.text((12, 10), f"SHOT {scene + 1}", fill=(255, 255, 255))
    if flash:
        image = Image.blend(image, Image.new("RGB", SIZE, "white"), 0.95)
    return image.tobytes()


def encode(ffmpeg, path, rate, pictures, extra_inputs=(), filters=()):
    cmd = [
        ffmpeg,
        "-nostdin",
        "-v",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "240x136",
        "-r",
        rate,
        "-i",
        "pipe:0",
        *extra_inputs,
        *filters,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "20",
        "-threads",
        "1",
        "-map_metadata",
        "-1",
        "-movflags",
        "+faststart",
        str(path),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as process:
        for frame in pictures:
            process.stdin.write(frame)
        process.stdin.close()
        if process.wait():
            raise RuntimeError(f"FFmpeg could not write {path.name}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--speech", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=HERE)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    encode(
        args.ffmpeg,
        args.out / "briefing.mp4",
        "12",
        (picture(int(n >= 48) + int(n >= 102), n) for n in range(168)),
        [
            "-itsoffset",
            "1.25",
            "-i",
            str(args.speech),
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
        ],
    )
    encode(
        args.ffmpeg,
        args.out / "vfr-cuts.mp4",
        "24000/1001",
        (picture(int(n >= 14) + int(n >= 32), n) for n in range(55)),
        filters=[
            "-vf",
            "settb=1/24000,setpts=(N+floor(N/7))*1001",
            "-fps_mode",
            "vfr",
            "-enc_time_base",
            "1:24000",
            "-video_track_timescale",
            "24000",
            "-output_ts_offset",
            "2",
        ],
    )
    encode(
        args.ffmpeg,
        args.out / "flash-pan.mp4",
        "24",
        (picture(0, n, flash=n == 32) for n in range(72)),
    )


if __name__ == "__main__":
    main()
