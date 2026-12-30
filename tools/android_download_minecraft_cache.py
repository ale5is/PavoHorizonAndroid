#!/usr/bin/env python3
"""Download the pinned Minecraft 26.3 client/assets locally and export an Android import ZIP.

The ZIP is written only to the user's chosen local path. It is not committed or uploaded.
"""
from concurrent.futures import ThreadPoolExecutor
import argparse
import hashlib
import json
from pathlib import Path
import os
import time
import urllib.request
import zipfile


ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_ROOT = ROOT / "upstream/horizon-078"
LOCK = UPSTREAM_ROOT / "research-lock.json"
USER_AGENT = "PavoHorizonAndroid-resource-cache/1.0"


def sha1_file(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.load(response)


def download_verified(url: str, destination: Path, expected_sha1: str, expected_size: int | None = None) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and sha1_file(destination) == expected_sha1:
        if expected_size is None or destination.stat().st_size == expected_size:
            return
    partial = destination.with_name(destination.name + ".part")
    for attempt in range(4):
        digest = hashlib.sha1()
        size = 0
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=120) as response, partial.open("wb") as output:
                while block := response.read(1024 * 1024):
                    output.write(block)
                    digest.update(block)
                    size += len(block)
            if digest.hexdigest() != expected_sha1:
                raise ValueError(f"SHA-1 mismatch for {destination.name}")
            if expected_size is not None and size != expected_size:
                raise ValueError(f"Size mismatch for {destination.name}: {size} != {expected_size}")
            os.replace(partial, destination)
            return
        except Exception:
            partial.unlink(missing_ok=True)
            if attempt == 3:
                raise
            time.sleep(1 + attempt)


def package_cache(
    cache_dir: Path,
    output: Path,
    expected_index_sha1: str,
    expected_client_sha1: str,
    expected_manifest_sha1: str,
    version: str,
) -> tuple[int, int]:
    manifest_path = cache_dir / "version.json"
    index_path = cache_dir / "asset-index.json"
    client_path = cache_dir / "client.jar"
    objects_dir = cache_dir / "objects"
    if not manifest_path.is_file() or not index_path.is_file() or not client_path.is_file():
        raise FileNotFoundError("Cache directory must contain version.json, asset-index.json and client.jar")
    if sha1_file(manifest_path) != expected_manifest_sha1:
        raise ValueError("Version metadata does not match the pinned Minecraft 26.3 manifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    client_meta = manifest.get("downloads", {}).get("client", {})
    if manifest.get("id") != version or client_meta.get("sha1") != expected_client_sha1:
        raise ValueError("Version metadata does not match the pinned Minecraft client")
    if manifest.get("assetIndex", {}).get("size") != index_path.stat().st_size:
        raise ValueError("Asset index size does not match pinned version metadata")
    if client_meta.get("size") != client_path.stat().st_size:
        raise ValueError("client.jar size does not match pinned version metadata")
    index_sha1 = sha1_file(index_path)
    if index_sha1 != expected_index_sha1 or manifest.get("assetIndex", {}).get("sha1") != index_sha1:
        raise ValueError("Asset index does not match the pinned Minecraft 26.3 version metadata")
    if sha1_file(client_path) != expected_client_sha1:
        raise ValueError("client.jar does not match the pinned Minecraft 26.3 client")
    index = json.loads(index_path.read_text(encoding="utf-8"))
    objects = index.get("objects")
    if not isinstance(objects, dict) or not objects:
        raise ValueError("Asset index has no objects map")
    expected: dict[str, int] = {}
    for item in objects.values():
        digest, size = item.get("hash"), item.get("size")
        if not isinstance(digest, str) or len(digest) != 40 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Asset index contains an invalid SHA-1")
        if not isinstance(size, int) or size < 0:
            raise ValueError("Asset index contains an invalid object size")
        if digest in expected and expected[digest] != size:
            raise ValueError("Asset index reuses an object hash with conflicting sizes")
        expected[digest] = size

    files: list[tuple[str, Path, str, int]] = [
        ("version.json", manifest_path, expected_manifest_sha1, manifest_path.stat().st_size),
        ("asset-index.json", index_path, index_sha1, index_path.stat().st_size),
        ("client.jar", client_path, expected_client_sha1, client_path.stat().st_size),
    ]
    total = sum(size for _, _, _, size in files)
    for digest, size in sorted(expected.items()):
        path = objects_dir / digest
        if not path.is_file():
            raise FileNotFoundError(f"Missing Minecraft asset object: {digest}")
        if path.stat().st_size != size or sha1_file(path) != digest:
            raise ValueError(f"Minecraft asset object failed size/SHA-1 validation: {digest}")
        files.append((f"objects/{digest}", path, digest, size))
        total += size

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".partial")
    temporary.unlink(missing_ok=True)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
            for archive_name, source, _, _ in files:
                archive.write(source, archive_name)
        with zipfile.ZipFile(temporary, "r") as archive:
            if archive.testzip() is not None:
                raise ValueError("Generated cache ZIP failed its CRC check")
            if len(archive.namelist()) != len(files):
                raise ValueError("Generated cache ZIP contains unexpected entries")
        os.replace(temporary, output)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return len(expected), total


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "builds/pavohorizon-android5/minecraft-26.3-cache-source")
    parser.add_argument("--output", type=Path, default=ROOT / "builds/pavohorizon-android5/minecraft-26.3-cache.zip")
    args = parser.parse_args()
    pins = json.loads(LOCK.read_text(encoding="utf-8"))["minecraft"]
    version = pins["version"]
    if version != "26.3":
        raise SystemExit(f"This Android importer currently supports Minecraft 26.3 only, not {version}")

    manifest_url = f"https://piston-meta.mojang.com/v1/packages/{pins['manifest_sha1']}/{version}.json"
    manifest_path = args.cache_dir / "version.json"
    download_verified(manifest_url, manifest_path, pins["manifest_sha1"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("id") != version:
        raise SystemExit("Pinned Mojang manifest returned a different Minecraft version")
    client = manifest["downloads"]["client"]
    if client["sha1"] != pins["client_sha1"]:
        raise SystemExit("Mojang's client artifact differs from the repository pin")
    asset_index = manifest["assetIndex"]
    if not isinstance(asset_index.get("sha1"), str) or len(asset_index["sha1"]) != 40:
        raise SystemExit("Mojang's pinned version metadata has no valid asset-index SHA-1")

    download_verified(client["url"], args.cache_dir / "client.jar", pins["client_sha1"], client["size"])
    download_verified(asset_index["url"], args.cache_dir / "asset-index.json", asset_index["sha1"], asset_index["size"])
    objects = json.loads((args.cache_dir / "asset-index.json").read_text(encoding="utf-8"))["objects"]
    unique: dict[str, int] = {}
    for item in objects.values():
        unique[item["hash"]] = item["size"]
    print(f"Downloading Minecraft {version}: {len(unique)} unique asset objects", flush=True)

    def one(item: tuple[str, int]) -> None:
        digest, size = item
        url = f"https://resources.download.minecraft.net/{digest[:2]}/{digest}"
        download_verified(url, args.cache_dir / "objects" / digest, digest, size)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(one, sorted(unique.items())))

    count, total = package_cache(
        args.cache_dir,
        args.output,
        asset_index["sha1"],
        pins["client_sha1"],
        pins["manifest_sha1"],
        version,
    )
    with args.output.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    report = args.output.with_suffix(args.output.suffix + ".sha256")
    report.write_text(f"{digest}  {args.output.name}\n", encoding="ascii")
    print(f"Minecraft {version} cache ready: {args.output}")
    print(f"Objects: {count}; uncompressed bytes: {total:,}; ZIP bytes: {args.output.stat().st_size:,}")
    print(f"SHA-256: {digest}")
    print("Copy this ZIP to a USB drive or the TV's Downloads folder, then choose Import resources in PavoHorizon.")


if __name__ == "__main__":
    main()
