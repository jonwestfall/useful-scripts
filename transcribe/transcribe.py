#!/usr/bin/env python3
"""Local audio/video transcription with Faster-Whisper. See README-transcribe.md."""
from __future__ import annotations

import argparse
import math
import os
from dataclasses import dataclass
from pathlib import Path
import sys
import tempfile
import textwrap

VERSION = "2.0.0"
FORMATS = {"txt": ".txt", "timed": ".timed.txt", "srt": ".srt", "vtt": ".vtt"}


@dataclass(frozen=True)
class Cue:
    """A nonempty transcript segment, timed in integer milliseconds."""
    start: int
    end: int
    text: str


def milliseconds(seconds: float) -> int:
    if not math.isfinite(seconds):
        raise ValueError(f"Invalid timestamp: {seconds}")
    return max(0, math.floor(seconds * 1000 + 0.5))


def timestamp(ms: int, separator: str = ".") -> str:
    """Format a timestamp without wrapping at 24 hours."""
    hours, remainder = divmod(ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, fraction = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{fraction:03d}"


def make_cue(segment) -> Cue | None:
    text = " ".join(segment.text.split())
    if not text:
        return None
    start = milliseconds(segment.start)
    end = max(start + 1, milliseconds(segment.end))
    return Cue(start, end, text)


def caption_lines(text: str, width: int, *, webvtt: bool = False) -> str:
    lines = textwrap.wrap(text, width=width, break_long_words=False,
                          break_on_hyphens=False) if width else [text]
    if webvtt:
        # Escape literal markup and the cue delimiter in the transcription.
        lines = [line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                 for line in lines]
    return "\n".join(lines)


def render(cues: list[Cue], fmt: str, width: int = 42) -> str:
    """Build one output format from the same transcription, without re-inference."""
    if fmt == "txt":
        return "".join(f"{cue.text}\n" for cue in cues)
    if fmt == "timed":
        return "".join(f"[{timestamp(cue.start)[:-4]}] {cue.text}\n" for cue in cues)
    if fmt not in ("srt", "vtt"):
        raise ValueError(f"Unknown output format: {fmt}")
    vtt = fmt == "vtt"
    sep = "." if vtt else ","
    blocks = []
    # Subtitle cues must be in nondecreasing start-time order; retain overlap.
    for number, cue in enumerate(sorted(cues, key=lambda item: item.start), 1):
        timing = f"{timestamp(cue.start, sep)} --> {timestamp(cue.end, sep)}"
        body = caption_lines(cue.text, width, webvtt=vtt)
        blocks.append(f"{number}\n{timing}\n{body}")
    header = "WEBVTT\n\n" if vtt else ""
    return header + ("\n\n".join(blocks) + "\n\n" if blocks else "")


def atomic_write(path: Path, content: str, overwrite: bool) -> None:
    """Stage a complete UTF-8 file beside its destination before publishing it."""
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                         dir=path.parent, prefix=".transcribe-",
                                         suffix=".tmp", delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(content)
        if overwrite:
            os.replace(temp_path, path)
        else:
            # On Windows, rename refuses an existing destination; on POSIX,
            # hard-link publication gives equivalent no-clobber behavior.
            if os.name == "nt":
                os.rename(temp_path, path)
            else:
                os.link(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def nonnegative_int(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return number


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Transcribe local media to TXT, timed TXT, SRT and WebVTT.",
        epilog="Example: py -3.12 transcribe.py recording.webm --formats srt vtt",
    )
    parser.add_argument("files", nargs="+", type=Path, help="Media file paths (quote spaces).")
    parser.add_argument("--version", action="version", version=f"transcribe.py {VERSION}")
    parser.add_argument("--model", default="small.en", help="Model name or local model directory (default: small.en).")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--compute-type", help="Default: int8 on CPU, float16 on CUDA.")
    parser.add_argument("--language", help="Language code, e.g. en or es; otherwise auto-detect (English-only models use English).")
    parser.add_argument("--formats", nargs="+", choices=tuple(FORMATS), default=list(FORMATS),
                        help="Output formats (default: all four). Put after input files.")
    parser.add_argument("--beam-size", type=positive_int, default=5)
    parser.add_argument("--no-vad", action="store_true", help="Disable silence filtering.")
    parser.add_argument("--offline", action="store_true", help="Require a cached or local model; no model downloads.")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing selected outputs; otherwise only create missing ones.")
    parser.add_argument("--line-width", type=nonnegative_int, default=42,
                        help="Target subtitle line width; 0 disables wrapping (default: 42).")
    parser.add_argument("--quiet", action="store_true", help="Suppress per-segment console text.")
    return parser.parse_args(argv)


def output_paths(path: Path, formats: list[str]) -> dict[str, Path]:
    return {fmt: path.with_suffix(FORMATS[fmt]) for fmt in dict.fromkeys(formats)}


def path_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def build_jobs(files, formats, overwrite):
    """Validate inputs and prevent cross-file output collisions before decoding."""
    jobs, errors = [], []
    input_keys = {path_key(path) for path in files}
    seen_inputs, reserved = set(), set()
    for path in files:
        try:
            key = path_key(path)
            if key in seen_inputs:
                continue
            seen_inputs.add(key)
            if not path.is_file():
                raise ValueError("File not found or not a regular file")
            outputs = output_paths(path, formats)
            keys = {path_key(out) for out in outputs.values()}
            if keys & input_keys:
                raise ValueError("Output would collide with an input file")
            if keys & reserved:
                raise ValueError("Output names collide with another input (same filename stem)")
            reserved.update(keys)
            pending = {fmt: out for fmt, out in outputs.items() if overwrite or not out.exists()}
            if pending:
                jobs.append((path, pending))
            else:
                print(f"Skipping {path.name}: all requested outputs already exist.")
        except (OSError, ValueError) as exc:
            errors.append(f"{path}: {exc}")
    return jobs, errors


def transcribe_file(model, path: Path, args) -> list[Cue]:
    print(f"\nTranscribing {path.name}...", flush=True)
    segments, info = model.transcribe(str(path), beam_size=args.beam_size,
                                      vad_filter=not args.no_vad, language=args.language)
    print(f"Language: {info.language}; duration: {info.duration:.1f} seconds", flush=True)
    cues = []
    # Faster-Whisper yields segments lazily. Finish inference before writing outputs.
    for segment in segments:
        cue = make_cue(segment)
        if cue is None:
            continue
        cues.append(cue)
        if not args.quiet:
            print(f"[{timestamp(cue.start)[:-4]}] {cue.text}", flush=True)
    return cues


def main(argv=None) -> int:
    args = parse_args(argv)
    # Avoid Windows legacy terminal encodings crashing on Unicode transcription.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    jobs, errors = build_jobs(args.files, args.formats, args.overwrite)
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if not jobs:
        return 1 if errors else 0
    compute_type = args.compute_type or ("int8" if args.device == "cpu" else "float16")
    try:
        from faster_whisper import WhisperModel
        print(f"Loading {args.model} ({args.device}, {compute_type})...", flush=True)
        model = WhisperModel(args.model, device=args.device, compute_type=compute_type,
                             local_files_only=args.offline)
    except Exception as exc:
        print(f"ERROR loading Whisper: {exc}\nSee README-transcribe.md for setup.", file=sys.stderr)
        return 1
    completed = 0
    for path, outputs in jobs:
        try:
            cues = transcribe_file(model, path, args)
            if not cues:
                print("WARNING: No speech detected. Output files will contain no cues.", file=sys.stderr)
            for fmt, out in outputs.items():
                try:
                    atomic_write(out, render(cues, fmt, args.line_width), args.overwrite)
                    print(f"Saved: {out}")
                except FileExistsError:
                    if args.overwrite:
                        raise
                    print(f"Skipping {out}: created by another process.")
            completed += 1
        except Exception as exc:
            errors.append(f"{path}: {exc}")
            print(f"ERROR: {path}: {exc}", file=sys.stderr)
            if "metadata_errors" in str(exc):
                print('PyAV compatibility fix: py -3.12 -m pip install "av<19"', file=sys.stderr)
    print(f"\nFinished: {completed} processed, {len(errors)} failed.")
    return 1 if errors else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        raise SystemExit(130)
