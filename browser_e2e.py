"""Browser-level integration check for the local Studio export path.

Run with Playwright and Chromium installed: python3 browser_e2e.py
"""
from pathlib import Path
import json
import subprocess
import tempfile
import threading

from playwright.sync_api import sync_playwright, expect

from studio import Workspace, make_server


def main():
    with tempfile.TemporaryDirectory(prefix="metarise-browser-") as directory:
        root = Path(directory)
        input_file = root / "source.webm"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
             "testsrc2=size=320x180:rate=20", "-f", "lavfi", "-i",
             "sine=frequency=440:sample_rate=48000", "-t", "3",
             "-c:v", "libvpx-vp9", "-c:a", "libopus", str(input_file)],
            check=True,
        )
        workspace = Workspace(root / "workspace")
        workspace.root.mkdir()
        with make_server(workspace) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(headless=True)
                    try:
                        page = browser.new_page(
                            viewport={"width": 1440, "height": 1000},
                            accept_downloads=True,
                        )
                        page.goto(f"http://127.0.0.1:{server.server_port}/")
                        expect(page.locator("#engineText")).to_have_text("FFmpeg ready")
                        page.locator("#fileInput").set_input_files(str(input_file))
                        expect(page.locator("#fileName")).to_have_text(input_file.name)
                        expect(page.locator("#run")).to_be_enabled()
                        page.locator("#resolution").select_option("360,640")
                        page.locator("#run").click()
                        expect(page.locator("#activityState")).to_have_text(
                            "Completed", timeout=90_000
                        )
                        expect(page.locator("#outputTab")).to_be_enabled()
                        with page.expect_download(timeout=15_000) as pending:
                            page.locator("#download").click()
                        exported = root / "export.mp4"
                        pending.value.save_as(str(exported))
                    finally:
                        browser.close()
                probe = json.loads(subprocess.check_output(
                    ["ffprobe", "-v", "error", "-show_streams", "-show_format",
                     "-of", "json", str(exported)]
                ))
                video = next(stream for stream in probe["streams"]
                             if stream["codec_type"] == "video")
                assert (video["width"], video["height"]) == (360, 640), video
                assert any(s["codec_type"] == "audio" for s in probe["streams"])
                assert abs(float(probe["format"]["duration"]) - 3) < .2
                print("Browser export passed: 360 × 640 MP4, audio preserved.")
            finally:
                server.shutdown()
                thread.join()
                if workspace.worker:
                    workspace.worker.join()


if __name__ == "__main__":
    main()
