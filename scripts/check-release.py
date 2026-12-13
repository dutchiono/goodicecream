#!/usr/bin/env python3
"""Check the built Good Ice Cream site before an operator stages it."""
import argparse
from functools import partial
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from struct import unpack
from threading import Thread
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import ProxyHandler, build_opener


class Entry(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = {"manifest": [], "module": [], "stylesheet": []}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("type") == "module" and attrs.get("src"):
            self.refs["module"].append(attrs["src"])
        if tag == "link" and attrs.get("href"):
            for rel in ("manifest", "stylesheet"):
                if rel in attrs.get("rel", "").lower().split():
                    self.refs[rel].append(attrs["href"])


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, _message, *_args):
        pass


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check(root):
    require(root.is_dir(), "dist output directory missing")
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        require(not path.is_symlink(), f"Symlink must not be published: {relative}")
        require(
            all(
                part not in {"node_modules", ".git", ".npmrc", ".env"}
                and not part.startswith(".env.")
                for part in relative.parts
            ),
            f"Private build material must not be published: {relative}",
        )

    opener = build_opener(ProxyHandler({}))
    with ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(QuietHandler, directory=str(root))
    ) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        origin = f"http://127.0.0.1:{server.server_port}/"
        try:
            def read(url):
                with opener.open(url, timeout=5) as response:
                    require(response.status == 200 and response.url == url, f"Expected direct HTTP 200: {url}")
                    return response.read()

            def local(base, value):
                require(isinstance(value, str) and bool(value), "Missing asset URL")
                resolved = urljoin(base, value)
                parts = urlsplit(resolved)
                require(
                    (parts.scheme, parts.netloc) == ("http", urlsplit(origin).netloc),
                    "Release asset must be served from this site",
                )
                require(
                    not parts.fragment and ".." not in unquote(parts.path).split("/"),
                    f"Unsupported release asset path: {parts.path}",
                )
                require((root / unquote(parts.path).lstrip("/")).is_file(), f"Missing built file: {parts.path}")
                return resolved

            page = read(origin)
            require(page == (root / "index.html").read_bytes(), "Homepage is not the built index")
            require(page == read(origin + "?characters=1"), "Character studio query does not serve the game")
            entry = Entry()
            entry.feed(page.decode())
            require(len(entry.refs["manifest"]) == 1, "Expected one manifest in the built index")
            require(entry.refs["module"], "No built module entry")
            for ref in entry.refs["module"]:
                url = local(origin, ref)
                require(urlsplit(url).path.endswith((".js", ".mjs")), "Unbuilt module entry")
                require(read(url), "Empty JavaScript module")
            styles = [
                s for s in entry.refs["stylesheet"]
                if not urlsplit(s).scheme and not urlsplit(s).netloc
            ]
            require(styles, "No built local stylesheet")
            for ref in styles:
                require(read(local(origin, ref)), "Empty local stylesheet")

            manifest_url = local(origin, entry.refs["manifest"][0])
            manifest = json.loads(read(manifest_url))
            dimensions = set()
            for icon in manifest.get("icons", []):
                data = read(local(manifest_url, icon.get("src")))
                require(
                    len(data) >= 33 and data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"),
                    "Manifest icon is not a PNG with a valid IHDR",
                )
                width, height = unpack(">II", data[16:24])
                require(f"{width}x{height}" in icon.get("sizes", "").split(), "Manifest icon dimensions mismatch")
                dimensions.add((width, height))
            require({(192, 192), (512, 512)} <= dimensions, "Missing required manifest icon size")
        finally:
            server.shutdown()
            worker.join(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    parser.add_argument("--rollback", type=Path, help="also verify the retained, independent rollback tree")
    args = parser.parse_args()
    try:
        candidate = args.dist.resolve(strict=True)
        rollback = None
        if args.rollback is not None:
            require(not args.dist.is_symlink() and not args.rollback.is_symlink(),
                    "Use the exact candidate and retained trees, not release pointers")
            rollback = args.rollback.resolve(strict=True)
            require(not candidate.samefile(rollback)
                    and not candidate.is_relative_to(rollback)
                    and not rollback.is_relative_to(candidate),
                    "Rollback must be a distinct, independent tree")
        check(candidate)
        if rollback is not None:
            try:
                check(rollback)
            except (OSError, ValueError) as error:
                raise ValueError(f"rollback candidate failed: {error}") from error
            print("Rollback smoke passed: retained homepage, character route, built assets, and manifest icons.")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Release smoke check failed: {error}\n")
    print("Release smoke passed: homepage, character route, built assets, and manifest icons.")
