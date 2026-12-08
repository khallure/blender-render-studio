import gzip
import os
import tempfile
import unittest

from render_studio.config import (
    parse_frame_range,
    parse_queue_text,
    parse_target,
)
from render_studio.environment import detect_blend_version


class TestConfigAndParser(unittest.TestCase):
    def test_parse_drive_urls_and_ids(self) -> None:
        t1 = parse_target("https://drive.google.com/file/d/19_597xpREeG7FmxXLuD-5s13fCOMkbf6/view?usp=sharing", "input")
        self.assertEqual(t1.kind, "gdrive_file")
        self.assertEqual(t1.value, "19_597xpREeG7FmxXLuD-5s13fCOMkbf6")

        t2 = parse_target("https://drive.google.com/drive/u/1/folders/1D_O_KoRejpA2H-qAKZgQeKgXvUrN-fTj?usp=sharing", "output")
        self.assertEqual(t2.kind, "gdrive_folder")
        self.assertEqual(t2.value, "1D_O_KoRejpA2H-qAKZgQeKgXvUrN-fTj")

        t3 = parse_target("1IZV-s7KTgxdknxldeCOFbUTfQZphaEzZ", "input")
        self.assertEqual(t3.kind, "gdrive_file")
        self.assertEqual(t3.value, "1IZV-s7KTgxdknxldeCOFbUTfQZphaEzZ")

        t4 = parse_target("1ZvwEJVAIFNO_CysOc0qsOpiGwz7oPvu5", "output")
        self.assertEqual(t4.kind, "gdrive_folder")
        self.assertEqual(t4.value, "1ZvwEJVAIFNO_CysOc0qsOpiGwz7oPvu5")

    def test_parse_local_quoted_and_special_tokens(self) -> None:
        t_up = parse_target("  UPLOAD_LOKAL ", "input")
        self.assertEqual(t_up.kind, "colab_upload")

        t_dl = parse_target("DOWNLOAD_LOKAL", "output")
        self.assertEqual(t_dl.kind, "colab_download")

        t_dd = parse_target("DRIVE_AND_DOWNLOAD", "output")
        self.assertEqual(t_dd.kind, "colab_drive_and_download")

        t_win = parse_target('"C:\\Users\\demo\\scene_v1.blend"', "input")
        self.assertEqual(t_win.kind, "local")
        self.assertEqual(t_win.value, r"C:\Users\demo\scene_v1.blend")

    def test_parse_frame_range(self) -> None:
        self.assertEqual(parse_frame_range(""), (None, None))
        self.assertEqual(parse_frame_range("1..120"), (1, 120))
        self.assertEqual(parse_frame_range("0-575"), (0, 575))
        self.assertEqual(parse_frame_range("10:20"), (10, 20))
        self.assertEqual(parse_frame_range("42"), (42, 42))
        with self.assertRaises(ValueError):
            parse_frame_range("100..10")

    def test_parse_queue_text(self) -> None:
        q = """
        # Comment ignored
        Kampung :: 1IZV-s7KTgxdknxldeCOFbUTfQZphaEzZ => 1ZvwEJVAIFNO_CysOc0qsOpiGwz7oPvu5
        "C:\\temp\\scene_a.blend" | "C:\\temp\\out_a"
        """
        jobs = parse_queue_text(q, preset="draft_fast", camera_mode="active_only", frame_range="1..10")
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0].tag, "P1")
        self.assertEqual(jobs[0].label, "Kampung")
        self.assertEqual(jobs[0].input_spec.kind, "gdrive_file")
        self.assertEqual(jobs[0].output_spec.kind, "gdrive_folder")
        self.assertEqual(jobs[1].tag, "P2")
        self.assertEqual(jobs[1].label, "scene_a")
        self.assertEqual(jobs[1].frame_start, 1)
        self.assertEqual(jobs[1].frame_end, 10)
        self.assertEqual(jobs[1].preset, "draft_fast")

    def test_detect_blend_version_raw_and_gzip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw_p = os.path.join(tmp, "raw42.blend")
            with open(raw_p, "wb") as fh:
                fh.write(b"BLENDER-v402" + b"\x00" * 52)
            self.assertEqual(detect_blend_version(raw_p), (4, 2))

            gz_p = os.path.join(tmp, "gz53.blend")
            with gzip.open(gz_p, "wb") as gz:
                gz.write(b"BLENDER17-01v0503" + b"\x00" * 52)
            self.assertEqual(detect_blend_version(gz_p), (5, 3))


if __name__ == "__main__":
    unittest.main()
