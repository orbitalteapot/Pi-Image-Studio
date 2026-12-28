"""Opens Studio with an empty project, a pretended build and a pretended kernel. For studio.test.js, and to look at the
page yourself: every port gets a Studio of its own.

    docker compose run --rm --publish 127.0.0.1:8201:8201 --entrypoint python3 pi tests/studio/serve.py 8201"""

import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import support  # noqa: F401
import fake_kernel
from piimage import build, kernel, studio

FAKE_BUILD = [sys.executable, str(Path(__file__).with_name("fake_build.py"))]


def main(ports: list[int]) -> None:
    kernel.Menu, kernel.versions, kernel.models = fake_kernel.Menu, fake_kernel.versions, fake_kernel.models
    build.os_versions = lambda _arch: {"newest": "trixie", "older": ["bookworm"], "fresh": True}
    with tempfile.TemporaryDirectory() as folder:
        for port in ports:
            project = Path(folder, str(port))
            (project / "customize").mkdir(parents=True)
            server = studio.make_server(project, "0.0.0.0", port, FAKE_BUILD)
            threading.Thread(target=server.serve_forever, daemon=True).start()
        print("Ready", flush=True)
        sys.stdin.read()  # Until the test ends, also when that is all of a sudden


if __name__ == "__main__":
    main([int(port) for port in sys.argv[1:]])
