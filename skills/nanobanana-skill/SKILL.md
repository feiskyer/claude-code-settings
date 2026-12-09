---
name: nanobanana-skill
description: 'Generate or edit images via Google Gemini (nanobanana), with optional Atlas Cloud text-to-image generation. This is the DEFAULT image skill — use whenever the user asks to generate, create, or edit an image and does NOT name another provider. Triggers: "nanobanana", "generate image", "create image", "edit image", "图片生成", "生成图片", "AI绘图", "图片编辑", "透明背景", "抠图", "图片放大", "超分", "upscale", "分层 SVG". Do NOT use for diagrams (架构图/流程图/时序图) — draw those with Mermaid or code instead.'
allowed-tools: Read, Write, Glob, Grep, Task, Bash(cat:*), Bash(ls:*), Bash(tree:*), Bash(python3:*)
---

# Nanobanana Image Generation Skill

Generate or edit images using Google Gemini API through the nanobanana tool. Atlas Cloud is available as an explicit, optional provider for text-to-image generation.

## Requirements

1. Configure the key for the provider you intend to use:
   - **Gemini (default):** `GEMINI_API_KEY` in `~/.nanobanana.env` or `export GEMINI_API_KEY=<your-api-key>`
   - **Atlas Cloud:** `ATLASCLOUD_API_KEY` in the environment
2. **Python3 with dependent packages installed**: google-genai (>=3.8.0 for the default NB3 model), Pillow, python-dotenv. They could be installed via `python3 -m pip install -r ${CLAUDE_SKILL_DIR}/requirements.txt` if not installed yet.
3. **Executable**: `${CLAUDE_SKILL_DIR}/nanobanana.py`

## Instructions

### For image generation

1. Ask the user for:
   - What they want to create (the prompt)
   - Desired aspect ratio/size (optional, defaults to 9:16 portrait)
   - Output filename (optional, auto-generates UUID if not specified)
   - Model preference (optional, defaults to gemini-nano-banana-3)
   - Resolution (optional, defaults to 1K)
   - Transparent background? (optional, for icons/stickers/logos/product cutouts)

2. Run the nanobanana script with appropriate parameters:

   ```bash
   python3 ${CLAUDE_SKILL_DIR}/nanobanana.py --prompt "description of image" --output "filename.png"
   ```

   To use Atlas Cloud instead of the default Gemini provider:

   ```bash
   python3 ${CLAUDE_SKILL_DIR}/nanobanana.py \
     --provider atlas \
     --prompt "description of image" \
     --output "filename.png"
   ```

3. Show the user the saved image path when complete

### For image editing

1. Ask the user for:
   - Input image file(s) to edit
   - What changes they want (the prompt)
   - Output filename (optional)

2. Run with input images (multiple images = multi-reference composition, e.g. try-on, product compositing):

   ```bash
   python3 ${CLAUDE_SKILL_DIR}/nanobanana.py --prompt "editing instructions" --input image1.png image2.png --output "edited.png"
   ```

3. Every NB3 run prints an `Interaction ID`. For follow-up tweaks on the same image, pass it with `--previous-id` instead of re-uploading — the model keeps the rest of the image consistent.

### Choosing the right NB3 feature

| User wants | Use |
|---|---|
| Icon, sticker, logo, cutout with no background | `--background transparent` (PNG output) |
| A sharper/bigger version of an existing image, unchanged | `--upscale --resolution 2K/4K/8K` |
| Poster/banner whose text and layout stay editable | `--svg` (saves `.svg` + preview `.png`) |
| Change only one region, keep everything else pixel-stable | `--mask mask.png` (white = edit, black = keep) |
| Change a region loosely | Draw arrows/boxes on the image itself and pass it as `--input` (soft mask) |
| Separate background and objects into layers | Prompt "decompose into a background layer and separate transparent foreground layers"; every layer is saved (`name.png`, `name-1.png`, …) |
| Thumbnail/storyboard/infographic from a video | `--video clip.mp4` or a YouTube URL |
| Accurate real landmark/object | `--image-search` |

## Available Options

### Providers (--provider)

- `gemini` (default) - Google Gemini generation and editing
- `atlas` - Atlas Cloud asynchronous text-to-image generation

Atlas Cloud uses `google/nano-banana/text-to-image-developer` by default. Override it with `--model` only when the selected Atlas model accepts the same `prompt` and `aspect_ratio` schema. Atlas edit models require public image URLs, so local `--input` editing remains on the Gemini provider. `--resolution`, `--no-search`, and `--no-think` are Gemini-only options.

Atlas submits each generation request once and polls the returned prediction until completion. Use `--poll-interval`, `--poll-timeout`, and `--request-timeout` to tune that bounded polling behavior. Set `ATLASCLOUD_MEDIA_API_BASE` only when a compatible Atlas Cloud media endpoint is required; the default is `https://api.atlascloud.ai/api/v1`. The separate `ATLASCLOUD_API_BASE` variable is commonly used for the OpenAI-compatible LLM endpoint and is intentionally ignored here.

### Aspect Ratios (--size)

- `1024x1024` (1:1) - Square
- `832x1248` (2:3) - Portrait
- `1248x832` (3:2) - Landscape
- `864x1184` (3:4) - Portrait
- `1184x864` (4:3) - Landscape
- `896x1152` (4:5) - Portrait
- `1152x896` (5:4) - Landscape
- `768x1344` (9:16) - Portrait (default)
- `1344x768` (16:9) - Landscape
- `1536x672` (21:9) - Ultra-wide

Aspect ratios can also be passed directly: `1:1 2:3 3:2 3:4 4:3 4:5 5:4 9:16 16:9 21:9`, plus NB3-only `1:4 4:1 1:8 8:1` (banners, long strips). Use `--size auto` to let the model choose from the prompt. `--upscale` ignores `--size` and keeps the source ratio.

### Models (--model)

- `gemini-nano-banana-3` (default) - Latest; Interactions API; supports all NB3-only options below
- `gemini-nano-banana-2.1` - Previous default
- `gemini-3.1-flash-image` - Previous fast model
- `gemini-3-pro-image` - Higher quality for detailed/complex scenes
- `gemini-2.5-flash-image` - Legacy model; no Google Search or thinking (auto-disabled), always outputs 1K regardless of `--resolution`
- `google/nano-banana/text-to-image-developer` (default for Atlas Cloud) - Fast text-to-image generation

### Resolution (--resolution)

- `512`
- `1K` (default)
- `2K` - recommended for dense text or fine texture
- `4K`
- `8K` - NB3 only; best via `--upscale` from a ≥2K source

### Other Options

- `--no-search` - Disable Google Search grounding (enabled by default)
- `--no-think` - Disable thinking/reasoning mode (NB3: thinking level `minimal`)
- Output format follows the `--output` extension (`.jpg`/`.jpeg` → JPEG, otherwise PNG)

### NB3-only options (error with other models)

- `--background {auto,transparent,opaque}` - `transparent` guarantees an RGBA PNG
- `--upscale` - Upscale the `--input` image (or `--previous-id` result) to `--resolution` (2K/4K/8K). Prompt optional. 8K needs a ≥2K source; upscale to 2K first if smaller
- `--svg` - Editable layered SVG (live text, named layers) + flattened PNG preview (search grounding is skipped automatically)
- `--mask MASK.png` - Binary mask edit. First `--input` is the base image (must be opaque, ideally ≤2K); mask must be a PNG with identical pixel size; extra `--input` images act as references
- `--video PATH_OR_URL` - Reference video (local file, YouTube URL, or `gs://` URI)
- `--image-search` - Add Google Image Search grounding on top of web search
- `--thinking-level {minimal,medium,high}` - Default medium; `high` for complex multi-step prompts
- `--previous-id ID` - Continue from an earlier interaction (multi-turn edit or upscale)

## Examples

### Generate a simple image

```bash
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py --prompt "A serene mountain landscape at sunset with a lake"
```

### Generate with specific size and output

```bash
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py \
  --prompt "Modern minimalist logo for a tech startup" \
  --size 1024x1024 \
  --output "logo.png"
```

### Generate landscape image with high resolution

```bash
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py \
  --prompt "Futuristic cityscape with flying cars" \
  --size 1344x768 \
  --resolution 2K \
  --output "cityscape.png"
```

### Edit existing images

```bash
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py \
  --prompt "Add a rainbow in the sky" \
  --input photo.png \
  --output "photo-with-rainbow.png"
```

### Transparent sticker / icon

```bash
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py \
  --prompt "A brass compass icon, isolated" \
  --size 1:1 --background transparent \
  --output "compass.png"
```

### Iterate, then upscale the result

```bash
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py --prompt "Editorial portrait of a red velvet gown" --output gown.png
# -> prints Interaction ID: <ID>
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py --previous-id <ID> --prompt "Make the background deep navy" --output gown-v2.png
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py --upscale --input gown-v2.png --resolution 4K --output gown-4k.png
```

### Editable layered SVG poster

```bash
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py \
  --prompt "Minimalist mid-century poster for a Paris jazz festival, title 'PARIS JAZZ 2026'" \
  --svg --size 3:4 --resolution 2K \
  --output "poster.png"   # also writes poster.svg
```

### Mask edit

```bash
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py \
  --prompt "Replace the mug in the masked area with a matte terracotta mug" \
  --input photo.png --mask mask.png \
  --output "photo-edited.png"
```

### Thumbnail from a video

```bash
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py \
  --prompt "Create a bold YouTube thumbnail summarizing this video" \
  --video "https://www.youtube.com/watch?v=VIDEO_ID" --size 16:9 \
  --output "thumb.png"
```

### Use a legacy model

```bash
python3 ${CLAUDE_SKILL_DIR}/nanobanana.py \
  --prompt "Detailed portrait of a cat in watercolor style" \
  --model gemini-3-pro-image \
  --output "cat-portrait.png"
```

## Error Handling

If the script fails:

- Check that `GEMINI_API_KEY` or `ATLASCLOUD_API_KEY` is set for the selected provider
- Verify input image files exist and are readable
- Ensure the output directory is writable
- If no image is generated, try making the prompt more specific about wanting an image
- `needs a newer SDK` → `python3 -m pip install -U 'google-genai>=3.8.0'` (legacy models still work on older SDKs)
- NB3 layer decomposition, SVG and 4K/8K upscales can take minutes; the client timeout is 5 minutes

## Best Practices

1. Be descriptive in prompts - include style, mood, colors, composition
2. For logos/graphics, use square aspect ratio (1024x1024)
3. For social media posts, use 9:16 for stories or 1:1 for posts
4. For wallpapers, use 16:9 or 21:9
5. Start with 1K resolution for testing, upgrade to 2K/4K for final output
6. Use gemini-nano-banana-3 (default) for everything; fall back to legacy models only if the user asks
7. Prototype at 1K, then `--upscale` the chosen result instead of regenerating at 4K/8K (cheaper, keeps the image unchanged)
