# Local video and audio transcription

**Script version:** 2.0.0 · **Updated:** 2026-12-14 · **Target:** Windows, Python 3.12

A free, local command-line utility for transcribing video and audio with Faster-Whisper. It generates plain text, timestamped text, SubRip (SRT), and WebVTT from the same inference pass. No paid API, account, or separate FFmpeg installation is needed for the normal workflow. The first installation and model download require internet access; audio and video are processed on the computer.

## 1. Files and installation

| File | Purpose |
| --- | --- |
| `transcribe.py` | Main command-line script |
| `requirements-transcribe.txt` | Known-compatible direct dependency constraints |
| `test_transcribe.py` | Offline tests for formatting, path handling, file protection, and the batch workflow |
| `README-transcribe.md` | This documentation and maintenance runbook |

Put the four files in a local folder, such as `C:\Tools\transcribe`. If replacing an existing installation, back up the old `transcribe.py` before copying the new script. From PowerShell:

```powershell
Set-Location "C:\Tools\transcribe"
py -3.12 -m pip install -r requirements-transcribe.txt
py -3.12 transcribe.py --version
py -3.12 -m pip check
```

Back up the old script before copying the new files (if it is still present):

```powershell
Copy-Item .\transcribe.py .\transcribe-v1.py
```

For a clean install or to avoid dependency conflicts with other tools, a dedicated virtual environment is recommended. On Windows, use the virtual environment's Python directly (no activation or execution-policy changes needed):

```powershell
py -3.12 -m venv .venv-transcribe
.\.venv-transcribe\Scripts\python.exe -m pip install -r requirements-transcribe.txt
.\.venv-transcribe\Scripts\python.exe transcribe.py --help
```

If using the virtual environment, replace `py -3.12` with `.\.venv-transcribe\Scripts\python.exe` in the examples below. Do not mix the two interpreters when installing or troubleshooting.

## 2. Everyday use

Run from the script directory or provide the full path to the script. A video may be anywhere on a local disk or a locally available synchronized folder.

```powershell
# All four formats (default)
py -3.12 transcribe.py "C:\Videos\lecture.webm"

# Only subtitle files
py -3.12 transcribe.py "C:\Videos\lecture.mp4" --formats srt vtt

# Only WebVTT, for example for a lecture caption upload
py -3.12 transcribe.py "C:\Videos\lecture.webm" --formats vtt

# Multiple files in one run
py -3.12 transcribe.py "lecture 1.webm" "lecture 2.mp4"

# All WebM files in a directory, using PowerShell to expand paths
py -3.12 transcribe.py (Get-ChildItem -LiteralPath 'C:\Videos' -Filter '*.webm' -File).FullName

# Recreate all selected outputs, including existing ones
py -3.12 transcribe.py "lecture.webm" --overwrite

# Use a previously downloaded model with no download attempts
py -3.12 transcribe.py "lecture.webm" --offline
```

MP4, WebM, MKV, MOV, MP3, WAV, M4A, and other formats readable by the installed PyAV/FFmpeg libraries can be used, provided there is a decodable audio stream. There is no extension whitelist. Quote filenames with spaces or brackets, such as `[Untitled Tue Dec 08 2026 14_16_50 GMT-0600 (Central Standard Time)].mp4`. The script treats each path literally; it does not expand wildcards. For OneDrive files, make sure the file is available locally (e.g., **Always keep on this device**).

### Outputs

For `lecture.webm`, the outputs appear in the video's directory:

| Output | Contents |
| --- | --- |
| `lecture.txt` | Plain transcript, one speech segment per line |
| `lecture.timed.txt` | Transcript prefixed by `[HH:MM:SS]` at the start of each segment |
| `lecture.srt` | Numbered subtitle cues, millisecond precision, widely supported in media players and editors |
| `lecture.vtt` | UTF-8 WebVTT, suitable for browsers, HTML video tracks and compatible LMS caption importers |

SRT example:

```text
1
00:00:01,250 --> 00:00:04,800
Welcome to today's class.
```

WebVTT example:

```text
WEBVTT

1
00:00:01.250 --> 00:00:04.800
Welcome to today's class.
```

**Existing outputs are preserved by default.** If a transcript exists but subtitles are missing, the script reruns inference and creates only the missing outputs. It does not try to reconstruct end times from old timestamped text. To guarantee all formats reflect the same new inference, use `--overwrite`. An empty existing output also counts as existing. Two videos with the same filename stem in the same directory share output names; rename or separate them before processing. The script detects collisions in a single batch, but cannot distinguish them across separate runs.

## 3. Options

| Option | Default | Meaning |
| --- | --- | --- |
| `--model` | `small.en` | Whisper model name or path to a local Faster-Whisper model directory |
| `--device` | `cpu` | Use `cpu` or `cuda` (compatible NVIDIA GPU) |
| `--compute-type` | `int8` on CPU, `float16` on CUDA | CTranslate2 numerical precision; hardware dependent |
| `--formats` | `txt timed srt vtt` | Select one or more; place after the media paths |
| `--language` | Automatic / English for `.en` models | Language code, e.g. `en`, `es`, `fr` |
| `--beam-size` | `5` | Decoder search width; smaller values may be faster |
| `--no-vad` | Off | Disable voice activity detection (silence filtering) |
| `--line-width` | `42` | Soft target for characters per subtitle line; `0` disables wrapping |
| `--offline` | Off | Require a local or cached model; disable model downloads |
| `--overwrite` | Off | Replace existing selected output files |
| `--quiet` | Off | Suppress segment text on the console; still show status/errors |
| `--help`, `--version` | — | Usage help or script version; no model load |

### Model choices and examples

`base.en` is a lighter/faster English model; `small.en` is the balanced default; `medium.en` may improve accuracy at higher compute cost. Use a multilingual model (e.g., `small`, `medium`, `turbo`, `large-v3`) for non-English speech. Actual accuracy and speed vary with the audio and hardware.

```powershell
py -3.12 transcribe.py "lecture.webm" --model medium.en --overwrite
py -3.12 transcribe.py "interview.mp4" --model small --language es
py -3.12 transcribe.py "lecture.mp4" --model base.en --quiet
py -3.12 transcribe.py "lecture.mp4" --device cuda --compute-type float16
```

CPU is the supported default for this runbook. CUDA requires an appropriate NVIDIA driver and the CUDA/cuDNN libraries compatible with the installed CTranslate2 version; see the upstream README rather than guessing DLL versions. An AMD or integrated GPU is not supported by this script's CUDA option.

## 4. How it works

1. `parse_args()` validates options. `build_jobs()` checks input paths, detects same-batch output conflicts, and identifies missing outputs (or all requested outputs with `--overwrite`).
2. `main()` initializes one `WhisperModel` for the entire batch. Faster-Whisper uses PyAV to decode audio from the source media, then CTranslate2 to run the model locally. The source media is not modified.
3. `transcribe_file()` calls `model.transcribe()` with voice activity detection enabled by default. It consumes the lazy segment iterator and collects text and source-relative start/end timestamps. Console progress is shown as segments arrive.
4. `make_cue()` normalizes whitespace, converts timestamps to integer milliseconds, ignores blank segments, and ensures a positive cue duration. `render()` uses the same cues for all requested outputs. SRT uses commas for fractional seconds; VTT uses periods and a `WEBVTT` header. VTT text markup-sensitive characters are escaped. Subtitle line wrapping is a display aid, not a change to timing.
5. `atomic_write()` stages each complete UTF-8 output in the same folder, then publishes it. Decode failures do not create partial transcripts; individual files are published independently, so a disk/write failure can still leave some formats completed. Existing files are not replaced unless explicitly requested.
6. Per-file failures are reported and the batch continues. A nonzero exit code signals at least one error (1) or user cancellation (130). A valid recording with no detected speech produces empty transcripts/SRT and a header-only VTT, plus a warning.

### Limits

This is automatic speech recognition, not human-edited closed captioning. It does not identify speakers, add sound-effect descriptions, translate speech, or embed subtitles in videos. Whisper can omit or hallucinate words, especially in noisy or quiet audio. Caption timing is at the model's segment level, not guaranteed frame-accurate. Lines wrap at about 42 characters but a cue can exceed two lines or contain a longer unbroken word; there is no reading-speed/duration optimization. Review lecture captions for names, specialized vocabulary, omissions, timing, and accessibility before releasing them to students. If a platform requires specific caption constraints, edit or validate the subtitles using a dedicated captioning tool. There is no real-media Windows integration test included in this delivery.

## 5. Maintenance and troubleshooting

### Known PyAV compatibility issue (December 2026)

Faster-Whisper 1.2.1 passes `metadata_errors` to `av.open()`. PyAV 19 removed that keyword, producing the error `TypeError: open() got an unexpected keyword argument 'metadata_errors'`. The supplied requirements intentionally keep Faster-Whisper at 1.2.1 and PyAV below 19. As of 2026-12-14, upstream source has a compatibility fix, but the latest published Faster-Whisper release verified was still 1.2.1.

```powershell
py -3.12 -m pip install -r requirements-transcribe.txt
py -3.12 -m pip show faster-whisper av ctranslate2
py -3.12 -m pip check
```

Do not indiscriminately upgrade PyAV while using this pinned Faster-Whisper version. When a new Faster-Whisper release includes the fix, test it in a separate virtual environment before changing the requirements.

### Other common issues

| Symptom | Action |
| --- | --- |
| `No module named faster_whisper` | Install the requirements using the same interpreter that runs the script. |
| File not found | Quote the full filename; check it with `Test-Path -LiteralPath`; download any online-only OneDrive file. |
| No audio stream / invalid data | Check playback and whether the source really contains audio. If necessary, re-export the recording. |
| No speech or omitted quiet speech | Try `--no-vad --overwrite`; compare a known section manually. |
| No output generated on rerun | The selected outputs may already exist; use `--overwrite` to regenerate them. |
| Model download fails | Check internet access, available disk space, and Hugging Face availability. Use `--offline` only with a previously cached/local model. |
| CUDA/DLL error | Use the default CPU mode or consult upstream GPU installation instructions for the current CTranslate2 version. |
| Windows access denied | Ensure the output directory is writable, and existing files aren't locked in another program. |

Models are normally cached by Hugging Face under `%USERPROFILE%\.cache\huggingface\hub` unless environment variables override that location. The same model is reused between runs with the same cache; do not delete it unless reclaiming disk space. If recordings contain sensitive material, use a local non-synced directory when needed: the script does not upload media, but OneDrive or other synchronization software can sync inputs or outputs independently.

### Routine maintenance checklist

1. Record installed package versions before making changes. In a dedicated environment, optionally capture all installed transitive versions for rollback:

   ```powershell
   .\.venv-transcribe\Scripts\python.exe -m pip freeze | Set-Content -Encoding ascii requirements-transcribe-lock.txt
   ```

2. Check the upstream Faster-Whisper release notes, PyAV compatibility and CTranslate2 requirements. The provided requirements constrain direct dependencies, not every transitive dependency.
3. Test upgrades in a fresh virtual environment. Update the two direct constraints deliberately, rather than upgrading the production environment blindly.
4. Run the offline tests (standard library only; no model download):

   ```powershell
   py -3.12 -m unittest -v test_transcribe
   ```

5. Run a short, known-good MP4 and WebM through the updated tool. Compare the text and captions with the spoken audio. Verify the SRT loads in a media player and the VTT loads in the intended video platform. Check Unicode, long timestamps, bracketed filenames, existing-output protection, and `--offline` after a model has been cached.
6. Only after those checks pass, copy the tested script/requirements into the regular Scripts folder; update the version constant and this runbook. Keep the previous files and dependency snapshot for rollback. For a saved lockfile, install into a clean environment using `python -m pip install -r requirements-transcribe-lock.txt`.

### Verification performed for this delivery

The script was syntax-checked and four automated tests passed in the authoring environment, including a simulated model, a failing input followed by a successful input, UTF-8 subtitle formatting, timestamp rollover, and file overwrite protection. Actual decoding, model execution, Windows-specific file publication, and LMS import must still be verified on the target computer.

### Upstream references

- Faster-Whisper repository and instructions: https://github.com/SYSTRAN/faster-whisper
- Published releases: https://pypi.org/project/faster-whisper/
- PyAV compatibility issue: https://github.com/SYSTRAN/faster-whisper/issues/1738
- Upstream decoder implementation: https://github.com/SYSTRAN/faster-whisper/blob/master/faster_whisper/audio.py
- WebVTT specification: https://www.w3.org/TR/webvtt/
