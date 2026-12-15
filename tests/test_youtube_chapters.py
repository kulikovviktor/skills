from pathlib import Path
import subprocess
import sys
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "skills/youtube-metadata/scripts/check_chapters.py"


class YouTubeChaptersTest(unittest.TestCase):
    def check_block(self, block, duration, valid):
        run = subprocess.run(
            [sys.executable, str(SCRIPT), "--duration", duration],
            input=block, text=True, capture_output=True,
        )
        self.assertEqual(run.returncode, 0 if valid else 1, (block, duration, run.stderr))
        if not valid:
            self.assertTrue(run.stderr.strip())
            self.assertNotIn("Traceback", run.stderr)

    def test_exact_minimum_and_new_cut(self):
        block = "00:00 Вступление\n\n00:10 В пути\n00:20 Приехали"
        self.check_block(block, "00:30", True)
        self.check_block(block, "00:29", False)
        self.check_block(block, "00:20", False)

    def test_hour_boundary(self):
        self.check_block("00:00 Начало\n59:50 Вход\n1:00:00 Выход", "1:00:10", True)

    def test_invalid_blocks(self):
        for block in [
            "", "00:00 Вход\n00:25 Выход",
            "00:01 Старт\n00:20 Остановка\n00:45 Финал",
            "00:00 Старт\n00:20 Остановка\n00:20 Финал",
            "00:00 Старт\n00:40 Остановка\n00:20 Финал",
            "00:00 Старт\n00:20 Остановка\n00:29 Финал",
            "00:00 Старт\n00:20 Остановка\n00:60 Финал",
            "00:00 Старт\n00:20 Остановка\n00:40  ",
            "00:00 Старт\n00:20 Остановка\n01:00 Финал\n03:00 Эпилог",
        ]:
            with self.subTest(block=block):
                self.check_block(block, "02:00", False)


if __name__ == "__main__":
    unittest.main()
