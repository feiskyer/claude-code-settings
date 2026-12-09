#!/usr/bin/env python3
# Generate or edit images using Google Gemini API (or Atlas Cloud, --provider atlas)
#
# gemini-nano-banana-3 (default) goes through the Interactions API, which is
# where its new features live (transparent backgrounds, 8K, upscale, layered
# SVG, binary masks, video input, multi-turn ids). Older models keep using
# generate_content unchanged.
import argparse
import base64
import mimetypes
import os
import time
import uuid
from io import BytesIO
from urllib.parse import quote

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image

# Load environment variables
load_dotenv(os.path.expanduser("~") + "/.nanobanana.env")

NB3_MODEL = "gemini-nano-banana-3"
LEGACY_MODELS = [
    "gemini-nano-banana-2.1",
    "gemini-3.1-flash-image",
    "gemini-3-pro-image",
    "gemini-2.5-flash-image",
]

# Size presets (kept for backward compatibility) to aspect ratio mapping
ASPECT_RATIO_MAP = {
    "1024x1024": "1:1",
    "832x1248": "2:3",
    "1248x832": "3:2",
    "864x1184": "3:4",
    "1184x864": "4:3",
    "896x1152": "4:5",
    "1152x896": "5:4",
    "768x1344": "9:16",
    "1344x768": "16:9",
    "1536x672": "21:9",
}
# Aspect ratios accepted directly via --size (1:4, 4:1, 1:8, 8:1 are new in NB3)
ASPECT_RATIOS = [
    "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4",
    "9:16", "16:9", "21:9", "1:4", "4:1", "1:8", "8:1",
]
SIZE_CHOICES = list(ASPECT_RATIO_MAP.keys()) + ASPECT_RATIOS + ["auto"]

DEFAULT_ATLAS_MODEL = "google/nano-banana/text-to-image-developer"
DEFAULT_ATLAS_API_BASE = "https://api.atlascloud.ai/api/v1"
ATLAS_TERMINAL_FAILURES = {"failed", "canceled", "cancelled"}


def resolve_aspect_ratio(size):
    """Return the aspect ratio string, or None to let the model decide."""
    if size == "auto":
        return None
    return ASPECT_RATIO_MAP.get(size, size)


def atlas_response_data(response):
    response.raise_for_status()
    body = response.json()
    if not isinstance(body, dict):
        raise TypeError("Atlas Cloud returned a non-object response.")
    code = body.get("code")
    if code not in (None, 0, 200):
        raise RuntimeError(
            body.get("message") or f"Atlas Cloud request failed with code {code}."
        )
    data = body.get("data", body)
    if not isinstance(data, dict):
        raise TypeError("Atlas Cloud response does not contain an object payload.")
    return data


def generate_with_atlas(args, aspect_ratio, api_key):
    """Text-to-image through Atlas Cloud; returns the image bytes."""
    api_base = os.getenv("ATLASCLOUD_MEDIA_API_BASE", DEFAULT_ATLAS_API_BASE).rstrip(
        "/"
    )
    model = args.model or DEFAULT_ATLAS_MODEL
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {"model": model, "prompt": args.prompt}
    if aspect_ratio:
        payload["aspect_ratio"] = aspect_ratio

    # Intentionally submit exactly once. A failed generation request must be retried by the user.
    submitted = atlas_response_data(
        httpx.post(
            f"{api_base}/model/generateImage",
            headers=headers,
            json=payload,
            timeout=args.request_timeout,
        )
    )
    prediction_id = submitted.get("id")
    if not prediction_id:
        raise ValueError("Atlas Cloud response does not contain a prediction id.")

    deadline = time.monotonic() + args.poll_timeout
    result = submitted
    while True:
        status = str(result.get("status", "")).lower()
        if status == "completed":
            break
        if status in ATLAS_TERMINAL_FAILURES:
            raise RuntimeError(
                result.get("error") or f"Atlas Cloud generation {status}."
            )
        if time.monotonic() >= deadline:
            raise TimeoutError(
                f"Atlas Cloud generation did not complete within {args.poll_timeout} seconds."
            )
        time.sleep(args.poll_interval)
        result = atlas_response_data(
            httpx.get(
                f"{api_base}/model/prediction/{quote(str(prediction_id), safe='')}",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=args.request_timeout,
            )
        )

    outputs = result.get("outputs")
    if not isinstance(outputs, list) or not outputs or not isinstance(outputs[0], str):
        raise ValueError("Atlas Cloud completed without an image output URL.")
    output = httpx.get(outputs[0], timeout=args.request_timeout)
    output.raise_for_status()
    return output.content


def run_atlas(args, api_key):
    """Text-to-image through Atlas Cloud."""
    print(f"Generating image via Atlas Cloud (size: {args.size}) with prompt: {args.prompt}")
    data = generate_with_atlas(args, resolve_aspect_ratio(args.size), api_key)
    Image.open(BytesIO(data)).save(args.output)
    print(f"\n\nImage saved to: {args.output}")
    return True


def parse_args():
    parser = argparse.ArgumentParser(
        description="Generate or edit images using Google Gemini API"
    )
    parser.add_argument(
        "--provider",
        choices=["gemini", "atlas"],
        default="gemini",
        help="Image provider (default: gemini). 'atlas' = Atlas Cloud text-to-image, "
        "billed per image to your Atlas Cloud account",
    )
    parser.add_argument(
        "--prompt",
        type=str,
        help="Prompt for image generation or editing (optional only with --upscale)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=f"nanobanana-{uuid.uuid4()}.png",
        help="Output image filename (default: nanobanana-<UUID>.png). "
        "Extension .jpg/.jpeg selects JPEG output.",
    )
    parser.add_argument(
        "--input",
        type=str,
        nargs="*",
        help="Input/reference image files. With --mask, the first one is the base image.",
    )
    parser.add_argument(
        "--size",
        type=str,
        default="768x1344",
        choices=SIZE_CHOICES,
        metavar="SIZE",
        help="Size preset (e.g. 768x1344), aspect ratio (e.g. 16:9, 1:4, 8:1) or "
        "'auto' to let the model decide (default: 768x1344 / 9:16)",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help=f"Model to use. Gemini: {NB3_MODEL} (default) or one of "
        f"{', '.join(LEGACY_MODELS)}. Atlas Cloud: any Atlas image model ID "
        f"(default: {DEFAULT_ATLAS_MODEL})",
    )
    parser.add_argument(
        "--resolution",
        type=str,
        default="1K",
        choices=["512", "1K", "2K", "4K", "8K"],
        help="Resolution of the generated image (default: 1K; 8K is NB3 only)",
    )
    parser.add_argument(
        "--no-search",
        action="store_true",
        default=False,
        help="Disable Google Search grounding (enabled by default)",
    )
    parser.add_argument(
        "--no-think",
        action="store_true",
        default=False,
        help="Disable thinking/reasoning (NB3: same as --thinking-level minimal)",
    )

    nb3 = parser.add_argument_group(f"{NB3_MODEL} only")
    nb3.add_argument(
        "--background",
        choices=["auto", "transparent", "opaque"],
        help="Background mode; 'transparent' produces an RGBA PNG",
    )
    nb3.add_argument(
        "--mask",
        type=str,
        help="Binary mask PNG (white=edit, black=keep), same pixel size as the "
        "first --input image",
    )
    nb3.add_argument(
        "--upscale",
        action="store_true",
        help="Upscale the --input image (or --previous-id result) to --resolution "
        "(2K/4K/8K); 8K needs a >=2K source",
    )
    nb3.add_argument(
        "--svg",
        action="store_true",
        help="Generate an editable layered SVG plus a PNG preview",
    )
    nb3.add_argument(
        "--video",
        type=str,
        help="Reference video: local file, YouTube URL or gs:// URI",
    )
    nb3.add_argument(
        "--image-search",
        action="store_true",
        help="Also ground with Google Image Search (for real landmarks/objects)",
    )
    nb3.add_argument(
        "--thinking-level",
        choices=["minimal", "medium", "high"],
        help="Reasoning depth (model default: medium)",
    )
    nb3.add_argument(
        "--previous-id",
        type=str,
        help="Interaction ID from an earlier run, for multi-turn edits/upscales",
    )

    atlas = parser.add_argument_group("Atlas Cloud (--provider atlas) only")
    atlas.add_argument(
        "--poll-interval",
        type=float,
        default=3.0,
        help="Result polling interval in seconds (default: 3)",
    )
    atlas.add_argument(
        "--poll-timeout",
        type=float,
        default=600.0,
        help="Result polling timeout in seconds (default: 600)",
    )
    atlas.add_argument(
        "--request-timeout",
        type=float,
        default=60.0,
        help="HTTP request timeout in seconds (default: 60)",
    )

    args = parser.parse_args()

    nb3_only = {
        "--background": args.background,
        "--mask": args.mask,
        "--upscale": args.upscale,
        "--svg": args.svg,
        "--video": args.video,
        "--image-search": args.image_search,
        "--thinking-level": args.thinking_level,
        "--previous-id": args.previous_id,
    }
    if args.provider == "atlas":
        used = [flag for flag, value in nb3_only.items() if value]
        if args.input:
            used.insert(0, "--input")
        if used:
            parser.error(
                f"{', '.join(used)} not supported with --provider atlas "
                "(text-to-image only)"
            )
        if not args.prompt:
            parser.error("--prompt is required")
        if min(args.poll_interval, args.poll_timeout, args.request_timeout) <= 0:
            parser.error("Atlas Cloud timeout and polling values must be positive.")
        api_key = os.getenv("ATLASCLOUD_API_KEY") or ""
        if not api_key:
            parser.error("Missing ATLASCLOUD_API_KEY environment variable.")
        return args, api_key

    args.model = args.model or NB3_MODEL
    if args.model not in [NB3_MODEL] + LEGACY_MODELS:
        parser.error(
            f"Unsupported Gemini model: {args.model} "
            f"(choose from {', '.join([NB3_MODEL] + LEGACY_MODELS)})"
        )
    if args.model != NB3_MODEL:
        used = [flag for flag, value in nb3_only.items() if value]
        if args.resolution == "8K":
            used.append("--resolution 8K")
        if used:
            parser.error(f"{', '.join(used)} only work with --model {NB3_MODEL}")

    if not args.prompt and not args.upscale:
        parser.error("--prompt is required (except with --upscale)")
    if args.upscale and args.svg:
        parser.error("--upscale and --svg cannot be combined")
    if args.upscale and not (args.input or args.previous_id):
        parser.error("--upscale needs an --input image or --previous-id")
    if args.mask and not args.input:
        parser.error("--mask needs the base image as the first --input")

    api_key = os.getenv("GEMINI_API_KEY") or ""
    if not api_key:
        parser.error(
            "Missing GEMINI_API_KEY environment variable. "
            "Set it in ~/.nanobanana.env or export it."
        )
    return args, api_key


def run_generate_content(args, api_key):
    """Legacy models: generate_content API."""
    client = genai.Client(api_key=api_key)
    aspect_ratio = resolve_aspect_ratio(args.size)

    contents = [args.prompt]
    if args.input:
        print(f"Editing images with prompt: {args.prompt}")
        print(f"Input images: {args.input}")
        for img_path in args.input:
            contents.append(Image.open(img_path))
    else:
        print(f"Generating image (size: {args.size}) with prompt: {args.prompt}")

    config_kwargs = {
        "response_modalities": ["TEXT", "IMAGE"],
        "image_config": types.ImageConfig(
            aspect_ratio=aspect_ratio,
            image_size=args.resolution,
        ),
    }
    # gemini-2.5 image models reject Google Search grounding and thinking
    legacy_model = args.model.startswith("gemini-2.5")
    if not args.no_search and not legacy_model:
        config_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
    if not args.no_think and not legacy_model:
        config_kwargs["thinking_config"] = types.ThinkingConfig(include_thoughts=True)

    response = client.models.generate_content(
        model=args.model,
        contents=contents,
        config=types.GenerateContentConfig(**config_kwargs),
    )

    if (
        response.candidates is None
        or len(response.candidates) == 0
        or response.candidates[0].content is None
        or response.candidates[0].content.parts is None
    ):
        raise ValueError("No data received from the API.")

    image_saved = False
    for part in response.candidates[0].content.parts:
        if part.text is not None:
            print(f"{part.text}", end="")
        elif part.inline_data is not None and part.inline_data.data is not None:
            # Skip draft images produced during thinking; keep only the final one
            if part.thought:
                continue
            Image.open(BytesIO(part.inline_data.data)).save(args.output)
            image_saved = True
            print(f"\n\nImage saved to: {args.output}")
    return image_saved


def image_part(path, reference_type=None):
    mime = mimetypes.guess_type(path)[0] or "image/png"
    with open(path, "rb") as f:
        part = {
            "type": "image",
            "mime_type": mime,
            "data": base64.b64encode(f.read()).decode("utf-8"),
        }
    if reference_type:
        part["annotations"] = [
            {"type": "image_metadata", "reference_type": reference_type}
        ]
    return part


def video_part(src):
    if src.startswith(("http://", "https://", "gs://")):
        return {"type": "video", "uri": src, "mime_type": "video/mp4"}
    mime = mimetypes.guess_type(src)[0] or "video/mp4"
    with open(src, "rb") as f:
        return {
            "type": "video",
            "mime_type": mime,
            "data": base64.b64encode(f.read()).decode("utf-8"),
        }


def check_mask(base_path, mask_path):
    if not mask_path.lower().endswith(".png"):
        raise ValueError("Mask must be a lossless PNG.")
    with Image.open(base_path) as base, Image.open(mask_path) as mask:
        if base.size != mask.size:
            raise ValueError(
                f"Mask size {mask.size} must match base image size {base.size}."
            )


class OutputNamer:
    """First raster image -> --output; extra ones -> name-1.png, ...; SVG -> name.svg."""

    def __init__(self, output):
        self.stem, ext = os.path.splitext(output)
        self.ext = ext or ".png"
        self.raster_count = 0

    def next(self, mime):
        if "svg" in mime:
            return f"{self.stem}.svg"
        suffix = f"-{self.raster_count}" if self.raster_count else ""
        self.raster_count += 1
        return f"{self.stem}{suffix}{self.ext}"


def run_interactions(args, api_key):
    """gemini-nano-banana-3: Interactions API."""
    if not hasattr(genai.Client, "interactions"):
        raise SystemExit(
            f"{NB3_MODEL} needs a newer SDK: python3 -m pip install -U 'google-genai>=3.8.0'"
        )
    client = genai.Client(
        api_key=api_key, http_options={"api_version": "v1beta", "timeout": 300_000}
    )

    # Input content
    inputs = []
    if args.input:
        if args.mask:
            check_mask(args.input[0], args.mask)
            inputs.append(image_part(args.input[0], "base_image"))
            inputs.append(image_part(args.mask, "mask"))
            inputs.extend(image_part(p) for p in args.input[1:])
        else:
            inputs.extend(image_part(p) for p in args.input)
    if args.video:
        inputs.append(video_part(args.video))
    if args.prompt:
        inputs.append({"type": "text", "text": args.prompt})

    # Response format
    is_jpeg = os.path.splitext(args.output)[1].lower() in (".jpg", ".jpeg")
    response_format = {
        "type": "image",
        "image_size": args.resolution,
        "mime_type": "image/jpeg" if is_jpeg else "image/png",
    }
    aspect_ratio = resolve_aspect_ratio(args.size)
    if aspect_ratio and not args.upscale:  # upscale keeps the source ratio
        response_format["aspect_ratio"] = aspect_ratio
    if args.background:
        if args.background == "transparent" and is_jpeg:
            raise ValueError("Transparent backgrounds need PNG output, not JPEG.")
        response_format["background"] = args.background

    # Generation config
    image_config = {}
    if args.upscale:
        image_config["task"] = "upscale"
    elif args.svg:
        image_config["task"] = "svg_layering"
    generation_config = {}
    if image_config:
        generation_config["image_config"] = image_config
    thinking_level = args.thinking_level or ("minimal" if args.no_think else None)
    if thinking_level and not args.upscale:
        generation_config["thinking_level"] = thinking_level

    request = {"model": NB3_MODEL, "response_format": response_format}
    if inputs:
        request["input"] = inputs
    if generation_config:
        request["generation_config"] = generation_config
    if args.previous_id:
        request["previous_interaction_id"] = args.previous_id
    if not args.upscale:
        request["response_modalities"] = ["text", "image"]
        # svg_layering rejects tools ("Search as tool is not enabled")
        if not args.no_search and not args.svg:
            search_types = ["web_search"]
            if args.image_search:
                search_types.append("image_search")
            request["tools"] = [
                {"type": "google_search", "search_types": search_types}
            ]

    mode = "Upscaling" if args.upscale else "Editing" if args.input else "Generating"
    print(f"{mode} with {NB3_MODEL} (size: {args.size}, resolution: {args.resolution})")
    if args.prompt:
        print(f"Prompt: {args.prompt}")
    if args.input:
        print(f"Input images: {args.input}" + (f", mask: {args.mask}" if args.mask else ""))

    interaction = client.interactions.create(**request)

    # Only model_output steps hold final results; thought steps hold drafts
    namer = OutputNamer(args.output)
    saved = []
    for step in interaction.steps or []:
        if step.type != "model_output":
            continue
        for item in step.content or []:
            if item.type == "text" and getattr(item, "text", None):
                print(item.text, end="")
            elif item.type == "image" and item.data:
                path = namer.next(str(item.mime_type or ""))
                with open(path, "wb") as f:
                    f.write(base64.b64decode(item.data))
                saved.append(path)

    for path in saved:
        print(f"\n\nImage saved to: {path}", end="")
    print(f"\n\nInteraction ID: {interaction.id}  (pass via --previous-id for follow-up edits)")
    return bool(saved)


def main():
    args, api_key = parse_args()
    if args.provider == "atlas":
        image_saved = run_atlas(args, api_key)
    elif args.model == NB3_MODEL:
        image_saved = run_interactions(args, api_key)
    else:
        image_saved = run_generate_content(args, api_key)

    if not image_saved:
        print(
            "\n\nWarning: No image data found in the API response. This usually means "
            "the model returned only text. Please try again with a different prompt "
            "to make image generation more clear."
        )


if __name__ == "__main__":
    main()
