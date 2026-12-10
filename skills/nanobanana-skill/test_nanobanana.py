import importlib.util
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

MODULE_PATH = Path(__file__).with_name("nanobanana.py")
SPEC = importlib.util.spec_from_file_location("nanobanana", MODULE_PATH)
nanobanana = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(nanobanana)


def response(payload=None, content=b""):
    result = Mock()
    result.json.return_value = payload
    result.content = content
    return result


class AtlasGenerationTests(unittest.TestCase):
    def setUp(self):
        self.args = SimpleNamespace(
            model=None,
            prompt="A paper-cut mountain landscape",
            request_timeout=30.0,
            poll_timeout=10.0,
            poll_interval=0.01,
        )

    @patch.object(nanobanana.time, "sleep")
    @patch.object(nanobanana.httpx, "get")
    @patch.object(nanobanana.httpx, "post")
    def test_submits_once_and_polls_until_completed(self, post, get, sleep):
        post.return_value = response(
            {"code": 200, "data": {"id": "prediction-1", "status": "starting"}}
        )
        get.side_effect = [
            response(
                {"code": 200, "data": {"id": "prediction-1", "status": "processing"}}
            ),
            response(
                {
                    "code": 200,
                    "data": {
                        "id": "prediction-1",
                        "status": "completed",
                        "outputs": ["https://cdn.example/image.png"],
                    },
                }
            ),
            response(content=b"image-bytes"),
        ]

        with patch.dict(
            os.environ,
            {"ATLASCLOUD_API_BASE": "https://api.atlascloud.ai/v1"},
        ):
            os.environ.pop("ATLASCLOUD_MEDIA_API_BASE", None)
            generated = nanobanana.generate_with_atlas(self.args, "16:9", "test-key")

        self.assertEqual(generated, b"image-bytes")
        post.assert_called_once()
        self.assertEqual(
            post.call_args.args[0],
            "https://api.atlascloud.ai/api/v1/model/generateImage",
        )
        self.assertEqual(
            post.call_args.kwargs["json"]["model"], nanobanana.DEFAULT_ATLAS_MODEL
        )
        self.assertEqual(post.call_args.kwargs["json"]["aspect_ratio"], "16:9")
        self.assertEqual(
            get.call_args_list,
            [
                call(
                    "https://api.atlascloud.ai/api/v1/model/prediction/prediction-1",
                    headers={"Authorization": "Bearer test-key"},
                    timeout=30.0,
                ),
                call(
                    "https://api.atlascloud.ai/api/v1/model/prediction/prediction-1",
                    headers={"Authorization": "Bearer test-key"},
                    timeout=30.0,
                ),
                call("https://cdn.example/image.png", timeout=30.0),
            ],
        )
        self.assertEqual(sleep.call_count, 2)

    @patch.object(nanobanana.httpx, "post")
    def test_rejects_failed_submit_without_retry(self, post):
        post.return_value = response({"code": 500, "message": "provider unavailable"})

        with self.assertRaisesRegex(RuntimeError, "provider unavailable"):
            nanobanana.generate_with_atlas(self.args, "1:1", "test-key")

        post.assert_called_once()


class GeminiModelSelectionTests(unittest.TestCase):
    def run_main(self, *extra):
        client = Mock()
        part = Mock(text=None, thought=False)
        part.inline_data.data = b"png"
        client.models.generate_content.return_value.candidates = [
            Mock(content=Mock(parts=[part]))
        ]
        argv = ["nanobanana.py", "--prompt", "a cat", "--output", "out.png", *extra]
        with (
            patch("sys.argv", argv),
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch.object(nanobanana.genai, "Client", return_value=client),
            patch.object(nanobanana.Image, "open", return_value=Mock()),
        ):
            nanobanana.main()
        return client.models.generate_content.call_args.kwargs

    def test_default_gemini_model_uses_interactions_api(self):
        argv = ["nanobanana.py", "--prompt", "a cat", "--output", "out.png"]
        with (
            patch("sys.argv", argv),
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch.object(nanobanana, "run_interactions", return_value=True) as run,
            patch.object(nanobanana, "run_atlas") as atlas,
        ):
            nanobanana.main()
        self.assertEqual(run.call_args.args[0].model, nanobanana.NB3_MODEL)
        atlas.assert_not_called()

    def test_gemini_2_1_keeps_search_and_thinking(self):
        kwargs = self.run_main("--model", "gemini-nano-banana-2.1")

        self.assertEqual(kwargs["model"], "gemini-nano-banana-2.1")
        self.assertIsNotNone(kwargs["config"].tools)
        self.assertIsNotNone(kwargs["config"].thinking_config)

    def test_legacy_gemini_model_disables_search_and_thinking(self):
        kwargs = self.run_main("--model", "gemini-2.5-flash-image")

        self.assertEqual(kwargs["model"], "gemini-2.5-flash-image")
        self.assertIsNone(kwargs["config"].tools)
        self.assertIsNone(kwargs["config"].thinking_config)

    def test_rejects_unknown_gemini_model(self):
        with self.assertRaises(SystemExit):
            self.run_main("--model", "google/nano-banana/text-to-image-developer")


class AtlasCliTests(unittest.TestCase):
    def parse(self, *extra, key="test-key"):
        argv = ["nanobanana.py", "--provider", "atlas", "--output", "out.png", *extra]
        env = {"ATLASCLOUD_API_KEY": key} if key else {}
        with patch("sys.argv", argv), patch.dict(os.environ, env, clear=True):
            return nanobanana.parse_args()

    def test_atlas_accepts_any_model_and_uses_atlas_key(self):
        args, api_key = self.parse("--prompt", "a cat", "--model", "google/nano-banana-2/text-to-image")
        self.assertEqual(api_key, "test-key")
        self.assertEqual(args.model, "google/nano-banana-2/text-to-image")

    def test_atlas_rejects_editing_and_nb3_only_flags(self):
        for extra in (["--input", "a.png"], ["--upscale"], ["--svg"], ["--background", "transparent"]):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                self.parse("--prompt", "a cat", *extra)

    def test_atlas_requires_prompt_and_key(self):
        with self.assertRaises(SystemExit):
            self.parse()
        with self.assertRaises(SystemExit):
            self.parse("--prompt", "a cat", key=None)

    @patch.object(nanobanana.httpx, "get")
    @patch.object(nanobanana.httpx, "post")
    def test_auto_size_omits_aspect_ratio(self, post, get):
        post.return_value = response({"code": 200, "data": {"id": "p1", "status": "completed",
                                                            "outputs": ["https://cdn.example/x.png"]}})
        get.return_value = response(content=b"png")
        argv = ["nanobanana.py", "--provider", "atlas", "--prompt", "a cat", "--size", "auto",
                "--output", "out.png"]
        with (
            patch("sys.argv", argv),
            patch.dict(os.environ, {"ATLASCLOUD_API_KEY": "test-key"}),
            patch.object(nanobanana.Image, "open", return_value=Mock()),
        ):
            nanobanana.main()
        payload = post.call_args.kwargs["json"]
        self.assertNotIn("aspect_ratio", payload)
        self.assertEqual(payload["model"], nanobanana.DEFAULT_ATLAS_MODEL)


if __name__ == "__main__":
    unittest.main()
