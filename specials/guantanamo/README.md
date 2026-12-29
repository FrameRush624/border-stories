# Guantanamo paired documentary production

This is an isolated one-off production mode. It does not read or modify the daily topic queue, history, or skipped-topic lists.

## Run locally / in the repository environment

Preview only (default; does not publish):
```bash
python border_bot.py guantanamo_pair
```

Publish both videos after rendering and quality checks:
```bash
python border_bot.py guantanamo_pair --upload
```

The publish flag uploads the long documentary first, then adds its YouTube URL to the Short description and uploads the Short. It uses the repository's configured YouTube credentials and privacy setting.

## Fixed voice
- Provider: Edge TTS only
- Voice: `en-US-AndrewNeural`
- Rate: `+5%`
- No gTTS or alternate-voice fallback. Edge TTS failure stops the special production.

## Runtime gate
The long video must render between 600 and 720 seconds. If it falls outside this range, the run stops before the Short is rendered and before either video is uploaded. Actual duration is measured from the rendered audio/video, not guessed from word count.

## Outputs
Files are written to `work_guantanamo/`:
- `final.mp4` — long documentary
- `guantanamo_thumbnail.jpg` — long thumbnail
- `guantanamo_short.mp4` — companion Short
- `guantanamo_short_cover.jpg` — Short cover

## Editorial note
The current renderer uses Wikimedia Commons image search with a generated map fallback. Review the actual image choices and map labels before publication. The Guantanamo lease perimeter is not represented as a surveyed legal boundary: the map marks the bay's location only. The December 2026 Havana strikes are not represented as strikes on Guantanamo.
