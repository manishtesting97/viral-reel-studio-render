"""Local immutable uploads and portable, validated scene assignments."""
from hashlib import file_digest
import json
import math
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import tempfile
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4
from xml.etree import ElementTree as ET

from production_plan import BRAND_DIR, PROJECTS, ROOT, load, save

LIBRARY = ROOT / "assets" / "library"
ID = r"[a-f0-9]{32}"
SIDE = "scene-assets.json"
MODES = ("ai", "image", "video", "hybrid")
MAX_LAYERS = 12
FORMATS = {
    "glb": ("model", None, None),
    "png": ("image", "png_pipe", "png"), "jpg": ("image", "jpeg_pipe", "mjpeg"),
    "webp": ("image", "webp_pipe", "webp"), "svg": ("image", "svg_pipe", "svg"),
    "mp4": ("video", "mp4", None), "mov": ("video", "mov", None),
    "webm": ("video", "webm", None),
    "wav": ("audio", "wav", None), "mp3": ("audio", "mp3", "mp3"),
    "m4a": ("audio", "m4a", "aac"), "flac": ("audio", "flac", "flac"),
    "ogg": ("audio", "ogg", None),
}
ACCEPT = ",".join("." + ext for ext in (*FORMATS, "jpeg"))
SAFE_ID = r"[a-z0-9][a-z0-9-]{0,63}"


# Reviewed source files only. Pin both model and preview bytes.
LICENSED_MODELS = (
    ("Server Rack", "server-room/server-rack", "Technology",
     ("cloud computing", "cloud infrastructure", "data center", "data centre", "datacenter", "server rack"),
     "42U cabinet with mesh doors, servers, storage, switches and patch cables. Depicts physical infrastructure.",
     "eaf004f935ade2c9e2bc606e2ca9591af1282880bdee6b29e118f8bdf2df8a6e",
     "322f9675c08e2e7e992ea8f2543693c804842a1d2bcaef23e2e5d7d6472ff341"),
    ("Burger", "food/burger", "Food",
     ("burger", "cheeseburger", "hamburger"),
     "Layered cheeseburger with a sesame bun, patty, cheese, tomato, lettuce and onion.",
     "7b49f9e4e28cec668432d654d847741464abbe1e1eb833c82179de4ef5d6a174",
     "ac320d69d61ec044a317e50433b7a66a8a18b9bbb71d2b75e8662c3efa4179f8"),
)


# Reviewed public file variants. IDs are stable scene references, independent of the
# provider URL, while each deployed catalog pins the exact bytes and license.
REVIEWED_ASSETS = {
    "ebda3fb610dc56b6aa6e506661a62d01": {
        "name": "Wooden street lantern", "format": "glb", "kind": "model", "provider": "khronos",
        "description": "Old wooden street light with detailed baked surface maps and a static fixture. "
                       "Use for historical lighting or street furniture; no moving parts or clips.",
        "keywords": ["lantern", "street light", "street lighting", "lamp post", "historical lighting"],
        "author": "Microsoft (initial model by sbtron)",
        "source": "https://github.com/KhronosGroup/glTF-Sample-Assets/blob/e124e8d8d7330a5372bc2b4d00d39a4a9d7997ea/Models/Lantern/README.md",
        "download": "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/e124e8d8d7330a5372bc2b4d00d39a4a9d7997ea/Models/Lantern/glTF-Binary/Lantern.glb",
        "license": "CC0 1.0", "licenseUrl": "https://creativecommons.org/publicdomain/zero/1.0/",
        "sha256": "a79458c4b02d695187a952f23a63b8bf278e7bc3d316a3c2a314f2d6974181f1", "bytes": 9564264,
        "animationClips": [],
    },
    "19bb5ec303d65d4e975936ccd20f7ae5": {
        "name": "Cutaway electric motor", "format": "jpg", "kind": "image", "provider": "commons",
        "description": "Photograph of an open electric motor exposing the shaft, rotor and windings. "
                       "Use as an annotated cutaway still, not as an animated or product-specific model.",
        "keywords": ["electric motor", "electric motors", "motor cutaway", "rotor", "motor windings", "electromechanical"],
        "author": "Nenad Stojković (Shixart1985)",
        "source": "https://commons.wikimedia.org/wiki/File:Detailed_view_of_a_cutaway_electric_motor_showing_inner_components.jpg",
        "download": "https://upload.wikimedia.org/wikipedia/commons/2/24/Detailed_view_of_a_cutaway_electric_motor_showing_inner_components.jpg",
        "license": "CC BY 2.0", "licenseUrl": "https://creativecommons.org/licenses/by/2.0/",
        "sha256": "2b383c54266e8b12b3badf0bd65df27db9ccfb3db2945127b4f51cf4d4718d7e", "bytes": 6779184,
    },
    "b7001eaeea8254bd44773bcd247e7869": {
        "name": "Cesium Man walking figure", "format": "glb", "kind": "model", "provider": "khronos",
        "fidelity": "Textured, natural-proportioned 3D figure in a branded suit",
        "description": "One embedded gait clip for a walking demonstration. The Cesium mark is excluded from the CC license. Use only as an illustrative figure and do not imply endorsement. No facial animation, glance or reaction clips.",
        "keywords": ["spotlight effect", "walking gait", "human gait", "body language", "walking animation"],
        "author": "Cesium",
        "source": "https://github.com/KhronosGroup/glTF-Sample-Assets/blob/e124e8d8d7330a5372bc2b4d00d39a4a9d7997ea/Models/CesiumMan/README.md",
        "download": "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/e124e8d8d7330a5372bc2b4d00d39a4a9d7997ea/Models/CesiumMan/glTF-Binary/CesiumMan.glb",
        "license": "CC BY 4.0", "licenseUrl": "https://creativecommons.org/licenses/by/4.0/",
        "sha256": "b7001eaeea8254bd44773bcd247e78696d94169388fbb2a1800fc69434e777d9", "bytes": 438044,
        "animationClips": [{"index": 0, "name": "Clip 0"}],
    },
    "a686ffd04b2aeb83e6b403ac7bde58e8": {
        "name": "Expressive smiling portrait", "format": "png", "kind": "image", "provider": "github-media",
        "fidelity": "1024 × 1024 portrait still",
        "description": "Close-up of a smile for illustrating facial expression or contrasting a neutral and smiling state. A separate depiction is required for embarrassment, a glance or a change of expression.",
        "keywords": ["spotlight effect", "facial expression", "facial expressions", "smile", "smiling", "nonverbal communication"],
        "author": "VideoIntoBlenderModel Contributors",
        "source": "https://github.com/s0ck3t/VideoIntoBlenderModel/blob/c1f1fa8f01524d60197c4d65306349e266d339cb/assets/licences.json",
        "download": "https://raw.githubusercontent.com/s0ck3t/VideoIntoBlenderModel/c1f1fa8f01524d60197c4d65306349e266d339cb/assets/image/expressive_portrait_smile.png",
        "license": "CC0 1.0", "licenseUrl": "https://creativecommons.org/publicdomain/zero/1.0/",
        "sha256": "a686ffd04b2aeb83e6b403ac7bde58e85571405312807c7b7b74b6bb051d6863", "bytes": 1696681,
    },
    "8112f9aee1ca28207138322791154183": {
        "name": "Isometric home office", "format": "glb", "kind": "model", "provider": "vinish",
        "fidelity": "Detailed stylized furnished cutaway",
        "description": "Static home-office set for spatial context, with no people or built-in motion.",
        "keywords": ["home office", "office interior", "remote work", "working from home", "office layout"],
        "author": "vinish.dev",
        "source": "https://vinish.dev/free-3d-models/isometric-rooms",
        "download": "https://vinish-models.pages.dev/isometric-rooms/isometric-home-office.glb",
        "license": "CC BY 4.0", "licenseUrl": "https://creativecommons.org/licenses/by/4.0/",
        "sha256": "8112f9aee1ca2820713832279115418355e94e46091e764246a3fbfb437f3c31", "bytes": 347444,
        "animationClips": [],
    },
    "eaf004f935ade2c9e2bc606e2ca9591a": {
        "name": "Server rack", "format": "glb", "kind": "model", "provider": "vinish",
        "fidelity": "Detailed static infrastructure model",
        "description": "42U rack with servers, storage, switches and patch cabling. Use to show the physical infrastructure behind cloud services or DevOps. No individual server animation clips.",
        "keywords": ["cloud computing", "cloud infrastructure", "cloud and devops", "data center", "data centre", "datacenter", "server rack"],
        "author": "vinish.dev",
        "source": "https://vinish.dev/free-3d-models/server-room",
        "download": "https://vinish-models.pages.dev/server-room/server-rack.glb",
        "license": "CC BY 4.0", "licenseUrl": "https://creativecommons.org/licenses/by/4.0/",
        "sha256": "eaf004f935ade2c9e2bc606e2ca9591af1282880bdee6b29e118f8bdf2df8a6e", "bytes": 811540,
        "animationClips": [],
    },
    "ccc9c3ce56423720b09399c235153720": {
        "name": "Avocado half", "format": "glb", "kind": "model", "provider": "khronos",
        "fidelity": "Phototextured food model",
        "description": "Static avocado half showing the skin, flesh and pit for food, ingredient or seed anatomy explanations.",
        "keywords": ["avocado", "avocados", "avocado pit", "guacamole"],
        "author": "Microsoft",
        "source": "https://github.com/KhronosGroup/glTF-Sample-Assets/blob/e124e8d8d7330a5372bc2b4d00d39a4a9d7997ea/Models/Avocado/README.md",
        "download": "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/e124e8d8d7330a5372bc2b4d00d39a4a9d7997ea/Models/Avocado/glTF-Binary/Avocado.glb",
        "license": "CC0 1.0", "licenseUrl": "https://creativecommons.org/publicdomain/zero/1.0/",
        "sha256": "ccc9c3ce56423720b09399c2351537207cd5a65f859f9e6e2f30922762f3abd4", "bytes": 8110040,
        "animationClips": [],
    },
    "ecc3bafb6b00f2c8b810863c388e3768": {
        "name": "Barramundi fish", "format": "glb", "kind": "model", "provider": "khronos",
        "fidelity": "Phototextured fish model",
        "description": "Static barramundi with visible fins, scales and gill covers for fish anatomy, aquaculture or species education. No swimming clip or internal anatomy.",
        "keywords": ["barramundi", "asian sea bass", "fish anatomy", "fish fins", "fish scales"],
        "author": "Microsoft",
        "source": "https://github.com/KhronosGroup/glTF-Sample-Assets/blob/e124e8d8d7330a5372bc2b4d00d39a4a9d7997ea/Models/BarramundiFish/README.md",
        "download": "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/e124e8d8d7330a5372bc2b4d00d39a4a9d7997ea/Models/BarramundiFish/glTF-Binary/BarramundiFish.glb",
        "license": "CC0 1.0", "licenseUrl": "https://creativecommons.org/publicdomain/zero/1.0/",
        "sha256": "ecc3bafb6b00f2c8b810863c388e3768a7b7ea0d0335e8cb8c574c266e571f4a", "bytes": 12488144,
        "animationClips": [],
    },
}
REVIEWED_HOSTS = {
    "khronos": "raw.githubusercontent.com",
    "commons": "upload.wikimedia.org",
    "vinish": "vinish-models.pages.dev",
    "github-media": "raw.githubusercontent.com",
}
REVIEWED_LICENSES = {
    "CC0 1.0": "https://creativecommons.org/publicdomain/zero/1.0/",
    "CC BY 2.0": "https://creativecommons.org/licenses/by/2.0/",
    "CC BY 4.0": "https://creativecommons.org/licenses/by/4.0/",
}
REVIEWED_COUNT = 4
REVIEWED_BYTES = 32 * 1024**2
REVIEWED_REQUEST = "asset-requests.json"


def reviewed_record(ident):
    item = record(ident, REVIEWED_ASSETS)
    if (item["format"] not in {"glb", "png", "jpg", "webp"}
            or item["kind"] != FORMATS[item["format"]][0]
            or REVIEWED_LICENSES.get(item["license"]) != item["licenseUrl"]
            or not item["author"] or not item["source"].startswith("https://")
            or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])
            or not 0 < item["bytes"] <= 24 * 1024**2):
        raise ValueError("Invalid reviewed asset variant or license.")
    return item


def reviewed_path(ident):
    item = reviewed_record(ident)
    return Path("models" if item["kind"] == "model" else "reviewed") / f'{ident}.{item["format"]}'


def verify_reviewed_file(ident, path, root):
    item = reviewed_record(ident)
    if (path.is_symlink() or not path.resolve().is_relative_to(root.resolve())
            or not path.is_file() or path.stat().st_size != item["bytes"]
            or hash_file(path) != item["sha256"]):
        raise ValueError(f"Reviewed asset {item['name']} is missing or failed its pinned integrity check.")
    return path


def reviewed_source(ident):
    path = original(reviewed_record(ident))
    if path.exists() or path.is_symlink():
        return verify_reviewed_file(ident, path, LIBRARY)
    return None


def reviewed_scene_ids(scene):
    storyboard = scene.get("storyboard", {})
    ids = {part["asset"] for part in storyboard.get("model", {}).get("parts", [])
           if part.get("asset") in REVIEWED_ASSETS}
    for layer in storyboard.get("artwork", {}).get("layers", []):
        for shape in layer["shapes"]:
            if "libraryAsset" in shape:
                ident = shape["libraryAsset"]
                if reviewed_record(ident)["kind"] != "image":
                    raise ValueError("Artwork libraryAsset must name a reviewed raster image.")
                ids.add(ident)
    return ids


def reviewed_plan_ids(plan, assignments):
    ids = {ident for scene in plan["scenes"]
           if assignments.get(scene.get("id"), {}).get("mode") not in {"image", "video"}
           for ident in reviewed_scene_ids(scene)}
    if len(ids) > REVIEWED_COUNT or sum(reviewed_record(i)["bytes"] for i in ids) > REVIEWED_BYTES:
        raise ValueError("Selected reviewed assets exceed the per-production limit.")
    return ids


def reviewed_inventory(config):
    query = _terms(config["topic"] + " " + config.get("niche", ""))
    return [
        {**item, "id": ident, "credit": reviewed_credit(item),
         "availability": "cached" if reviewed_source(ident) else "hosted acquisition"}
        for ident, item in REVIEWED_ASSETS.items() if any(_terms(tag) in query for tag in item["keywords"])
    ]


def reviewed_credit(item):
    use = "Framed for this video." if item["kind"] == "image" else "Rendered for this video."
    return (f'{item["name"]} by {item["author"]} ({item["source"]}), '
            f'{item["license"]} ({item["licenseUrl"]}). {use}')

def download_reviewed(ident, target):
    """Fetch exact reviewed bytes. Decode and register only in the offline phase."""
    from http.client import HTTPSConnection
    from ipaddress import ip_address
    import socket
    import ssl
    from urllib.parse import urlsplit

    item = reviewed_record(ident)
    url = urlsplit(item["download"])
    if (url.scheme != "https" or url.netloc != REVIEWED_HOSTS.get(item["provider"])
            or not url.path.startswith("/") or url.query or url.fragment
            or re.search(r"[\\\x00-\x20\x7f]", url.path)):
        raise ValueError("Invalid reviewed HTTPS endpoint.")
    addresses = socket.getaddrinfo(url.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ip_address(address[4][0]).is_global
                            or ip_address(address[4][0]).is_multicast for address in addresses):
        raise ValueError("Reviewed asset endpoint did not resolve to public unicast addresses.")

    # GitHub-hosted IPv6 availability can differ from DNS publication.
    addresses.sort(key=lambda result: result[0] != socket.AF_INET)
    tls = ssl.create_default_context()

    class PinnedConnection(HTTPSConnection):
        def connect(self):
            # Connect to the validated address directly, while retaining the original
            # hostname for TLS SNI and certificate validation.
            for family, kind, protocol, _, address in addresses[:4]:
                raw = socket.socket(family, kind, protocol)
                try:
                    raw.settimeout(self.timeout / 4)
                    raw.connect(address)
                except OSError:
                    raw.close()
                    continue
                try:
                    raw.settimeout(self.timeout)
                    self.sock = tls.wrap_socket(raw, server_hostname=self.host)
                except BaseException:
                    raw.close()
                    raise
                return
            raise OSError("Reviewed asset endpoint did not connect to a validated public address.")

    connection = PinnedConnection(url.hostname, timeout=12, context=tls)
    try:
        connection.request("GET", url.path, headers={
            "Accept-Encoding": "identity",
            "User-Agent": "ViralReelStudio/1.0 (https://github.com/manishtesting97/viral-reel-studio-render)",
        })
        with connection.getresponse() as response:
            if response.status != 200 or response.getheader("Content-Encoding", "identity") != "identity":
                raise ValueError("Reviewed asset source returned an unsupported response or redirect.")
            declared = response.getheader("Content-Length")
            if declared is not None and declared != str(item["bytes"]):
                raise ValueError("Reviewed asset source returned an unexpected file size.")
            with target.open("xb") as dest:
                remaining = item["bytes"]
                while remaining:
                    chunk = response.read(min(remaining, 1024**2))
                    if not chunk:
                        raise ValueError("Reviewed asset download ended early.")
                    dest.write(chunk)
                    remaining -= len(chunk)
                if response.read(1):
                    raise ValueError("Reviewed asset exceeds its pinned file size.")
        verify_reviewed_file(ident, target, target.parent)
    finally:
        connection.close()


def acquire_reviewed(folder):
    """Downloader sandbox input is only a bounded list of reviewed IDs."""
    request = folder / REVIEWED_REQUEST
    if request.is_symlink() or request.stat().st_size > 1024:
        raise ValueError("Invalid reviewed asset request.")
    ids = load(request)
    if (not isinstance(ids, list) or len(ids) > REVIEWED_COUNT
            or any(not isinstance(i, str) for i in ids) or len(ids) != len(set(ids))
            or sum(reviewed_record(i)["bytes"] for i in ids) > REVIEWED_BYTES):
        raise ValueError("Invalid reviewed asset request inventory.")
    with tempfile.TemporaryDirectory(dir=folder) as work:
        staged = Path(work)
        for ident in ids:
            download_reviewed(ident, staged / reviewed_path(ident).name)
        staged.rename(folder / "downloads")


def register_reviewed(ident, source, root):
    item = reviewed_record(ident)
    verify_reviewed_file(ident, source, root)
    existing = catalog().get(ident)
    if existing and any(existing.get(key) != value for key, value in (
            ("sha256", item["sha256"]), ("format", item["format"]), ("kind", item["kind"]),
            ("scope", "global"), ("owner", ""),
    )):
        raise ValueError("Reviewed asset ID conflicts with the local catalog.")
    if existing and reviewed_source(ident):
        return
    provenance = {key: item[key] for key in (
        "name", "description", "keywords", "author", "source", "download", "license", "licenseUrl", "provider",
    )}
    provenance["modifications"] = "None to downloaded source bytes"
    provenance["credit"] = reviewed_credit(item)
    with source.open("rb") as stream:
        upload(stream, item["bytes"], item["bytes"], reviewed_path(ident).name, "global", "",
               provenance=provenance, asset_id=ident)


def register_returned_reviewed(project, plan, visuals, *, scene_id=None):
    assignments = saved(project)
    scenes = [s for s in plan["scenes"] if scene_id is None or s["id"] == scene_id]
    paths = [(ident, verify_reviewed_file(ident, visuals / "assets" / reviewed_path(ident), visuals))
             for ident in sorted(reviewed_plan_ids({"scenes": scenes}, assignments))]
    for ident, path in paths:
        register_reviewed(ident, path, visuals)

def _terms(value):
    return " " + " ".join(re.findall(r"[^\W_]+", value.casefold())) + " "


def relevant(project, config):
    """Return a bounded inventory scoped to this project and the saved brief."""
    query = _terms(config["topic"] + " " + config.get("niche", ""))
    topic = _terms(config["topic"])
    words = {w for w in topic.split() if len(w) > 3}
    ranked = []
    for asset in catalog().values():
        if not visible(asset, project, config) or asset["kind"] not in {"model", "image", "video"}:
            continue
        name = _terms(asset["name"])
        search = name + _terms(asset.get("description", ""))
        matches = sum(f" {w} " in search for w in words)
        name_matches = sum(f" {w} " in name for w in words)
        exact = any(_terms(tag) in query for tag in asset.get("keywords", []))
        path = original(asset)
        if (exact or matches) and path.is_file() and not path.is_symlink():
            recipe = asset["id"] in RECIPE_IDS
            ranked.append((int(exact), name_matches, not recipe, matches, asset))
    ranked.sort(key=lambda row: (*(-score for score in row[:4]), row[4]["name"], row[4]["id"]))
    return [asset for *_, asset in ranked[:6]]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _licensed_bytes(stem, suffix, expected, maximum):
    request = Request(f"https://vinish-models.pages.dev/{stem}.{suffix}", headers={"Accept-Encoding": "identity", "User-Agent": "Viral Reel Studio/1.0"})
    with build_opener(_NoRedirect).open(request, timeout=10) as response:
        data = response.read(maximum + 1)
    from hashlib import sha256
    if not 0 < len(data) <= maximum or sha256(data).hexdigest() != expected:
        raise ValueError("Licensed asset failed its pinned size or checksum check.")
    return data


def acquire_relevant(project, config, maximum):
    """Acquire at most one verified model without transmitting the brief or project media."""
    query = _terms(config["topic"] + " " + config.get("niche", ""))
    existing = relevant(project, config)
    if any(asset["kind"] == "model" for asset in existing):
        return
    for name, stem, category, keywords, description, digest, preview_digest in LICENSED_MODELS:
        if not any(_terms(tag) in query for tag in keywords):
            continue
        from io import BytesIO
        source = "https://vinish.dev/free-3d-models/" + stem.split("/")[0]
        payload = _licensed_bytes(stem, "glb", digest, min(maximum, 2 * 1024**2))
        preview = _licensed_bytes(stem, "webp", preview_digest, 256 * 1024)
        upload(BytesIO(payload), len(payload), maximum, name + ".glb", "global", "",
               provenance={"description": description, "category": category, "keywords": list(keywords),
                           "source": source, "download": f"https://vinish-models.pages.dev/{stem}.glb",
                           "license": "CC BY 4.0", "licenseUrl": "https://creativecommons.org/licenses/by/4.0/",
                           "credit": f"{name} by vinish.dev, CC BY 4.0 ({source})."},
               model_preview=preview)
        return


def hash_file(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def limit(config):
    size = config.get("assetMiB") or "128"
    if not isinstance(size, str) or not re.fullmatch(r"[0-9]{1,4}", size) or not 1 <= int(size) <= 1024:
        raise ValueError("Asset upload limit must be between 1 and 1024 MiB.")
    return int(size) * 1024**2


def label(value, maximum=160, *, multiline=False):
    if (not isinstance(value, str) or len(value) > maximum
            or any((ord(c) < 32 or ord(c) == 127) and not (multiline and c in "\n\r\t") for c in value)):
        raise ValueError("Invalid asset name or description.")
    return value.strip()


def scope_key(scope, owner):
    if scope == "global" and owner == "":
        return
    if not isinstance(owner, str) or not re.fullmatch(SAFE_ID, owner):
        raise ValueError("Invalid asset library owner.")
    if (scope == "project" and (PROJECTS / owner / "brief.json").is_file()
            or scope == "brand" and (BRAND_DIR / (owner + ".json")).is_file()):
        return
    raise ValueError("Choose an existing brand or project library.")


def catalog():
    path = LIBRARY / "catalog.json"
    if not path.is_file():
        return {}
    data = load(path)
    if data["version"] != 1:
        raise ValueError("Unsupported asset catalog version.")
    return data["assets"]


def record(asset_id, entries):
    if not isinstance(asset_id, str) or not re.fullmatch(ID, asset_id) or asset_id not in entries:
        raise ValueError(f"Missing or invalid asset ID: {str(asset_id)[:65]}")
    return entries[asset_id]


def blob(asset):
    sha = asset["sha256"]
    if not re.fullmatch(r"[a-f0-9]{64}", sha) or asset["format"] not in FORMATS:
        raise ValueError("Invalid asset file record.")
    return LIBRARY / "files" / sha


def original(asset):
    extension = asset.get("originalFormat", asset["format"])
    if extension not in FORMATS:
        raise ValueError("Invalid original media format.")
    return blob(asset) / f"original.{extension}"


def public(asset):
    if asset["kind"] == "model":
        available = asset.get("modelPreview") and (blob(asset) / "preview.webp").is_file()
        url = f'/asset-media/{asset["id"]}/preview' if available else None
        return {**asset, "url": url, "thumbnail": url}
    return {**asset, "url": f'/asset-media/{asset["id"]}/preview',
            "thumbnail": f'/asset-media/{asset["id"]}/thumb' if asset["kind"] != "audio" else None}


def visible(asset, project, plan):
    return asset["scope"] == "global" or (asset["scope"], asset["owner"]) in {
        ("project", project.name), ("brand", plan["brand"])}


def media(asset_id, variant):
    asset = record(asset_id, catalog())
    if asset["kind"] == "model":
        preview = blob(asset) / "preview.webp"
        if variant in {"preview", "thumb"} and asset.get("modelPreview") and preview.is_file():
            return preview
        raise ValueError("A preview is unavailable for this model.")
    suffix = {"image": "png", "video": "mp4", "audio": "mp3"}[asset["kind"]]
    if variant == "preview":
        path = blob(asset) / f"preview.{suffix}"
    elif variant == "thumb" and asset["kind"] != "audio":
        path = blob(asset) / "thumb.png"
    else:
        raise ValueError("Invalid asset preview.")
    if path.is_symlink() or not path.resolve().is_relative_to(LIBRARY.resolve()):
        raise ValueError("Invalid asset preview path.")
    return path


def ffmpeg(*args, timeout=90):
    result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", *map(str, args)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=timeout)
    if result.returncode:
        raise ValueError("Media decoding or conversion failed. Check the file and its format.")


def svg_safe(source):
    if source.stat().st_size > 1024**2:
        raise ValueError("SVG exceeds the 1 MiB XML limit.")
    raw = source.read_bytes().decode("utf-8")
    scan = re.sub(r"^\ufeff?\s*<\?xml\s+version=['\"]1\.0['\"](?:\s+encoding=['\"][Uu][Tt][Ff]-8['\"])?\s*\?>",
                  "", raw, count=1)
    if "<!" in raw or "<?" in scan:
        raise ValueError("SVG declarations and processing instructions are unsupported.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as error:
        raise ValueError("Invalid SVG XML.") from error
    ns = "{http://www.w3.org/2000/svg}"
    elements = {"svg", "g", "defs", "title", "desc", "path", "rect", "circle", "ellipse", "line",
                "polyline", "polygon", "linearGradient", "radialGradient", "stop", "clipPath", "text", "tspan"}
    attrs = set(("id width height viewBox preserveAspectRatio fill fill-rule fill-opacity stroke stroke-width "
                 "stroke-opacity stroke-linecap stroke-linejoin stroke-dasharray opacity transform d x y x1 x2 y1 y2 "
                 "cx cy r rx ry points gradientUnits gradientTransform offset stop-color stop-opacity clip-path "
                 "font-size font-family font-weight text-anchor dx dy").split())
    if root.tag != ns + "svg":
        raise ValueError("Use a standalone SVG with the standard namespace.")
    for i, node in enumerate(root.iter()):
        if i >= 5000 or not node.tag.startswith(ns) or node.tag[len(ns):] not in elements:
            raise ValueError("SVG contains unsupported or active elements.")
        for name, value in node.attrib.items():
            if (name not in attrs or re.search(r"(?i)url\s*\(|[:\\]", value)
                    and not (name in {"fill", "stroke", "clip-path"} and re.fullmatch(r"url\(#[\w.-]+\)", value))):
                raise ValueError("SVG contains unsupported attributes or external references.")
    for name in ("width", "height"):
        value = root.get(name)
        if value and not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]+)?(?:px|%)?", value):
            raise ValueError("SVG dimensions are unsupported.")


def input_options(ext):
    container = FORMATS[ext][1]
    demuxer = {"mp4": "mov", "m4a": "mov", "webm": "matroska"}.get(container, container)
    return ("-protocol_whitelist", "file", "-f", demuxer)


def inspect_glb(source):
    import struct

    size = source.stat().st_size
    if not 20 <= size <= 24 * 1024**2:
        raise ValueError("Use a self-contained GLB no larger than 24 MiB.")
    try:
        with source.open("rb") as stream:
            magic, version, total, length, kind = struct.unpack("<4sIII4s", stream.read(20))
            if (magic, version, total, kind) != (b"glTF", 2, size, b"JSON") or not 0 < length <= min(size - 28, 2**20):
                raise ValueError("Invalid GLB 2.0 header.")
            gltf = json.loads(stream.read(length))
            binary, kind = struct.unpack("<I4s", stream.read(8))
            if kind != b"BIN\x00" or binary + length + 28 != size:
                raise ValueError("GLB must contain one embedded binary chunk.")
        buffers = gltf["buffers"]
        if len(buffers) != 1 or "uri" in buffers[0] or not 0 < buffers[0]["byteLength"] <= binary:
            raise ValueError("GLB buffers must be embedded.")
        for image in gltf.get("images", []):
            if "uri" in image or "bufferView" not in image or image.get("mimeType") not in {"image/png", "image/jpeg"}:
                raise ValueError("GLB textures must be embedded PNG or JPEG images.")
        # Restrict allocation and draw calls before the browser parses the model.
        nodes, meshes = gltf["nodes"], gltf["meshes"]
        accessors = gltf["accessors"]
        if (not 0 < len(nodes) <= 128 or not 0 < len(meshes) <= 64 or len(accessors) > 512
                or len(gltf.get("images", [])) > 8
                or gltf.get("extensionsRequired")
                or any("extensions" in item for item in [*nodes, *meshes, *gltf.get("textures", [])])
                or sum(a["count"] for a in accessors) > 900_000
                or any(type(a["count"]) is not int or a["count"] <= 0 for a in accessors)
                or sum(len(m["primitives"]) for m in meshes) > 96):
            raise ValueError("GLB exceeds the supported complexity or needs an unsupported decoder.")
        views = gltf["bufferViews"]
        for view in views:
            offset, count = view.get("byteOffset", 0), view["byteLength"]
            if "extensions" in view or view["buffer"] != 0 or not 0 <= offset < offset + count <= buffers[0]["byteLength"]:
                raise ValueError("Invalid GLB buffer view.")
        for i, node in enumerate(nodes):
            children = node.get("children", [])
            if any(type(child) is not int or not 0 <= child < len(nodes) for child in children):
                raise ValueError(f"Invalid children for GLB node {i}.")
        parents = [child for node in nodes for child in node.get("children", [])]
        if len(set(parents)) != len(parents):
            raise ValueError("GLB nodes may have only one parent.")
        visiting, visited = set(), set()

        def visit(i):
            if i in visiting:
                raise ValueError("GLB node hierarchy contains a cycle.")
            if i in visited:
                return
            visiting.add(i)
            for child in nodes[i].get("children", []):
                visit(child)
            visiting.remove(i)
            visited.add(i)

        for i in range(len(nodes)):
            visit(i)
        with source.open("rb") as stream:
            for image in gltf.get("images", []):
                index = image["bufferView"]
                if type(index) is not int or not 0 <= index < len(views):
                    raise ValueError("Invalid GLB image buffer view.")
                view = views[index]
                stream.seek(28 + length + view.get("byteOffset", 0))
                image_data = stream.read(view["byteLength"])
                ext = "png" if image["mimeType"] == "image/png" else "jpg"
                result = subprocess.run(
                    ["ffprobe", "-v", "error", "-protocol_whitelist", "pipe", "-f", FORMATS[ext][1],
                     "-show_entries", "stream=width,height", "-of", "json", "-i", "pipe:0"],
                    input=image_data, capture_output=True, check=False, timeout=10)
                images = json.loads(result.stdout or "{}").get("streams", [])
                if result.returncode or len(images) != 1 or not (
                        0 < images[0]["width"] <= 2048 and 0 < images[0]["height"] <= 2048):
                    raise ValueError("GLB textures must decode and fit within 2048 × 2048 pixels.")
    except (KeyError, TypeError, AttributeError, struct.error, RecursionError, subprocess.TimeoutExpired) as error:
        raise ValueError("Malformed GLB model.") from error
    animations = gltf.get("animations", [])
    if not isinstance(animations, list) or len(animations) > 64:
        raise ValueError("GLB exceeds the supported animation clip count.")
    clips = []
    for index, animation in enumerate(animations):
        if not isinstance(animation, dict):
            raise ValueError("Malformed GLB animation.")
        name = animation.get("name", "")
        if not isinstance(name, str):
            raise ValueError("Malformed GLB animation name.")
        clips.append({"index": index, "name": re.sub(r"[^\w .-]", "", name)[:80] or f"Clip {index}"})
    return {"kind": "model", "animationClips": clips}


def model_source(project, plan, asset_id):
    if asset_id in REVIEWED_ASSETS and reviewed_record(asset_id)["kind"] == "model":
        source = reviewed_source(asset_id)
        if source is None:
            raise ValueError(f"Reviewed model {reviewed_record(asset_id)['name']} requires hosted acquisition.")
        return source
    asset = record(asset_id, catalog())
    if asset["kind"] != "model" or not visible(asset, project, plan):
        raise ValueError(f"Model asset {asset_id} is unavailable to this project.")
    path = original(asset)
    if path.is_symlink() or not path.resolve().is_relative_to(LIBRARY.resolve()) or not path.is_file():
        raise ValueError(f"Model asset {asset_id} is missing or invalid.")
    if hash_file(path) != asset["sha256"]:
        raise ValueError(f"Model asset {asset_id} failed its integrity check.")
    return path


def inspect(source, ext):
    if ext == "glb":
        return inspect_glb(source)
    kind, container, codec = FORMATS[ext]
    if ext == "svg":
        svg_safe(source)
    result = subprocess.run(["ffprobe", "-v", "error", *input_options(ext), "-show_format",
                             "-show_streams", "-of", "json", source], capture_output=True, check=False, timeout=25)
    if result.returncode:
        raise ValueError("Unrecognized or malformed media file.")
    raw = json.loads(result.stdout)
    format_info = raw.get("format", {})
    stream = next((s for s in raw.get("streams", []) if s["codec_type"] == ("audio" if kind == "audio" else "video")
                   and not s.get("disposition", {}).get("attached_pic")), None)
    if container not in format_info.get("format_name", "").split(",") or stream is None or codec and stream["codec_name"] != codec:
        raise ValueError("The uploaded file does not match its declared media format.")
    meta = {"kind": kind}
    if kind != "audio":
        w, h = stream["width"], stream["height"]
        if not (0 < w <= 8192 and 0 < h <= 8192 and w*h <= 36_000_000):
            raise ValueError("Asset has unsupported image dimensions.")
        rotation = next((s.get("rotation", 0) for s in stream.get("side_data_list", [])
                         if "rotation" in s), 0)
        meta.update(width=h if rotation % 180 else w, height=w if rotation % 180 else h)
    if kind != "image":
        duration = float(format_info.get("duration", 0))
        if not math.isfinite(duration) or not 0 < duration <= 3600:
            raise ValueError("Media duration must be known and at most one hour.")
        meta["duration"] = round(duration, 6)
    return meta


def previews(source, folder, meta):
    kind = meta["kind"]
    inputs = (*input_options(source.suffix[1:]), "-threads", "2", "-i", source)
    if kind == "audio":
        ffmpeg(*inputs, "-map", "0:a:0", "-vn", "-t", "60", "-c:a", "libmp3lame", folder / "preview.mp3")
        return
    ffmpeg(*inputs, "-map", "0:v:0", "-frames:v", "1", "-vf",
           "scale=320:320:force_original_aspect_ratio=decrease", "-threads", "1", folder / "thumb.png")
    if kind == "image":
        ffmpeg(*inputs, "-map", "0:v:0", "-frames:v", "1", "-vf",
               "scale=w='min(1920,iw)':h='min(1920,ih)':force_original_aspect_ratio=decrease",
               "-threads", "1", folder / "preview.png")
    else:
        ffmpeg(*inputs, "-map", "0:v:0", "-an", "-t", "30", "-vf",
               "fps=24,scale=640:640:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
               "-threads", "2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
               "-map_metadata", "-1", "-movflags", "+faststart", folder / "preview.mp4")


def upload(stream, length, maximum, filename, scope, owner, *, provenance=None, model_preview=None, asset_id=None):
    scope_key(scope, owner)
    name = label(filename)
    if not name or name in {".", ".."} or PureWindowsPath(name).name != name or "/" in name or ":" in name:
        raise ValueError("Unsafe asset filename.")
    ext = Path(name).suffix.lower().lstrip(".")
    ext = "jpg" if ext == "jpeg" else ext
    if ext not in FORMATS or not 0 < length <= maximum:
        raise ValueError("Unsupported asset type or upload exceeds the configured limit.")
    LIBRARY.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=LIBRARY) as folder:
        temp = Path(folder)
        source = temp / f"original.{ext}"
        with source.open("xb") as output:
            remaining = length
            while remaining:
                data = stream.read(min(remaining, 1024**2))
                if not data or len(data) > remaining:
                    raise ValueError("Asset upload was incomplete.")
                output.write(data)
                remaining -= len(data)
        sha = hash_file(source)
        entries = catalog()
        meta = inspect(source, ext)
        if asset_id in REVIEWED_ASSETS and meta.get("animationClips") != reviewed_record(asset_id).get("animationClips"):
            raise ValueError("Reviewed asset clip inventory differs from its catalog entry.")
        if asset_id in entries and (entries[asset_id]["sha256"] != sha
                                    or (entries[asset_id]["scope"], entries[asset_id]["owner"]) != (scope, owner)):
            raise ValueError("Asset ID conflicts with the existing catalog.")
        same = next((a for a in entries.values() if a["sha256"] == sha
                     and (asset_id is None or a["id"] == asset_id)
                     and (a["scope"], a["owner"]) == (scope, owner)), None)
        if same:
            if meta["kind"] == "model" and "animationClips" in meta:
                same["animationClips"] = meta["animationClips"]
                save(LIBRARY / "catalog.json", {"version": 1, "assets": entries})
            if provenance:
                same.update(provenance)
                if model_preview:
                    (blob(same) / "preview.webp").write_bytes(model_preview)
                    same["modelPreview"] = True
                save(LIBRARY / "catalog.json", {"version": 1, "assets": entries})
            return {"asset": public(same), "duplicate": True}
        asset = {"id": asset_id or uuid4().hex, "scope": scope, "owner": owner, "name": name, "filename": name,
                 "description": "", "format": ext, "bytes": length, "sha256": sha, **meta}
        target = blob(asset)
        if target.is_symlink() or not target.resolve().is_relative_to(LIBRARY.resolve()):
            raise ValueError("Unsafe asset store destination.")
        if not target.exists():
            if meta["kind"] != "model":
                previews(source, temp, meta)
            target.parent.mkdir(exist_ok=True)
            temp.rename(target)
        else:
            existing = next((a for a in entries.values() if a["sha256"] == sha), None)
            if existing:
                asset["originalFormat"] = existing.get("originalFormat", existing["format"])
            elif not (target / source.name).is_file():
                source.rename(target / source.name)
        if provenance:
            asset.update(provenance)
        if model_preview:
            (target / "preview.webp").write_bytes(model_preview)
            asset["modelPreview"] = True
        entries[asset["id"]] = asset
        save(LIBRARY / "catalog.json", {"version": 1, "assets": entries})
        return {"asset": public(asset), "duplicate": False}


def edit(asset_id, data):
    import sponsorship

    entries = catalog()
    asset = record(asset_id, entries)
    if data.get("action") == "delete" or data.get("scope", asset["scope"]) != "global":
        if any(asset_id in sponsorship.references(profile) for profile in sponsorship.profiles().values()):
            raise ValueError("Asset is assigned to a sponsor profile. Remove that reference first.")
    if data.get("action") == "delete":
        if data.get("confirmed") is not True:
            raise ValueError("Confirm asset deletion.")
        for path in PROJECTS.glob(f"*/{SIDE}"):
            if any(layer["asset"] == asset_id for scene in load(path)["scenes"].values() for layer in scene["layers"]):
                raise ValueError(f"Asset is assigned in project {path.parent.name}. Remove the assignment first.")
        del entries[asset_id]
    elif data.get("action") == "edit":
        asset["name"] = label(data.get("name")) or asset["filename"]
        asset["description"] = label(data.get("description", ""), 2000, multiline=True)
        scope, owner = data.get("scope", asset["scope"]), data.get("owner", asset["owner"])
        scope_key(scope, owner)
        if (scope, owner) != (asset["scope"], asset["owner"]):
            for path in PROJECTS.glob(f"*/{SIDE}"):
                if any(layer["asset"] == asset_id for scene in load(path)["scenes"].values() for layer in scene["layers"]):
                    updated = {**asset, "scope": scope, "owner": owner}
                    if not visible(updated, path.parent, load(path.parent / "brief.json")):
                        raise ValueError(f"New scope would hide the asset from project {path.parent.name}.")
            asset.update(scope=scope, owner=owner)
    else:
        raise ValueError("Unknown asset action.")
    save(LIBRARY / "catalog.json", {"version": 1, "assets": entries})
    if data["action"] == "delete" and not any(a["sha256"] == asset["sha256"] for a in entries.values()):
        shutil.rmtree(blob(asset))
    return {"saved": True}


def number(obj, key, default, low, high):
    value = obj.get(key, default)
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{key} must be between {low:g} and {high:g}.")
    return value


def choice(obj, key, values):
    value = obj.get(key, values[0])
    if value not in values:
        raise ValueError(f"Unsupported asset {key}.")
    return value


def assignment(value, assets, duration):
    if not isinstance(value, dict):
        raise ValueError("Use a scene assignment JSON object.")
    mode = choice(value, "mode", MODES)
    layers = value.get("layers", [])
    if not isinstance(layers, list) or len(layers) > MAX_LAYERS or mode in {"image", "video"} and not layers:
        raise ValueError("Choose at least one asset for an image/video scene; maximum 12 layers.")
    if mode == "ai" and layers:
        raise ValueError("Use Hybrid to show assets with the reviewed visual.")
    cleaned = []
    for layer in layers:
        if not isinstance(layer, dict):
            raise ValueError("Each media layer must be a JSON object.")
        asset = record(layer.get("asset"), assets)
        kind = asset["kind"]
        if kind in {"audio", "model"} or mode in {"image", "video"} and kind != mode:
            raise ValueError("The selected asset type does not match the scene mode.")
        start = number(layer, "start", 0, 0, duration)
        end = number(layer, "end", duration, start, duration)
        if end - start < 0.001:
            raise ValueError("Asset timing must span a positive interval inside the scene.")
        row = dict(asset=asset["id"], start=start, end=end,
                   fit=choice(layer, "fit", ("contain", "cover")), placement=choice(layer, "placement", ("foreground", "background")),
                   layout=choice(layer, "layout", ("safe", "full", "laptop", "mobile")),
                   motion=choice(layer, "motion", ("static", "fade", "slide", "depth")),
                   x=number(layer, "x", 50, 0, 100), y=number(layer, "y", 50, 0, 100),
                   cropX=number(layer, "cropX", 50, 0, 100), cropY=number(layer, "cropY", 50, 0, 100),
                   scale=number(layer, "scale", 1, .1, 3), opacity=number(layer, "opacity", 1, 0, 1),
                   callout=label(layer.get("callout", ""), 100),
                   highlight=layer.get("highlight") is True)
        if kind == "video":
            trim_in = number(layer, "trimIn", 0, 0, asset["duration"])
            trim_out = number(layer, "trimOut", asset["duration"], trim_in, asset["duration"])
            speed = number(layer, "speed", 1, .25, 4)
            if trim_out - trim_in < .04:
                raise ValueError("Video trim must be at least 0.04 seconds.")
            row.update(trimIn=trim_in, trimOut=trim_out, speed=speed)
        cleaned.append(row)
    return {"mode": mode, "instructions": label(value.get("instructions", ""), 2000, multiline=True), "layers": cleaned}


def saved(project):
    path = project / SIDE
    if not path.is_file():
        return {}
    data = load(path)
    if data["version"] != 1:
        raise ValueError("Unsupported scene asset version.")
    return data["scenes"]


def scene_duration(scene):
    return round(scene["end"] - scene["start"], 6)


def for_project(project, plan, timing=None, *, verify=False):
    slots = saved(project)
    if not slots:
        return {}, {}
    scenes = {s["id"]: s for s in (timing or plan)["scenes"]}
    if not slots.keys() <= scenes.keys():
        raise ValueError("Scene asset references no longer match the plan. Remove old scene assignments.")
    entries = {key: asset for key, asset in catalog().items() if visible(asset, project, plan)}
    normalized = {sid: assignment(value, entries, scene_duration(scenes[sid])) for sid, value in slots.items()}
    used = {layer["asset"] for scene in normalized.values() for layer in scene["layers"]}
    subset = {key: entries[key] for key in sorted(used)}
    if verify:
        for asset in subset.values():
            path = original(asset)
            if (path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(LIBRARY.resolve())
                    or hash_file(path) != asset["sha256"]):
                raise ValueError(f'Asset missing or checksum changed: {asset["name"]}')
    return normalized, subset


def put_scene(project, sid, value, plan, timing=None):
    scenes = {s["id"]: s for s in (timing or plan)["scenes"]}
    slots = saved(project)
    if value is None:
        slots.pop(sid, None)
    else:
        if sid not in scenes:
            raise ValueError("Unknown scene.")
        entries = {key: asset for key, asset in catalog().items() if visible(asset, project, plan)}
        slots[sid] = assignment(value, entries, scene_duration(scenes[sid]))
    save(project / SIDE, {"version": 1, "scenes": slots})
    return slots

# Versioned original teaching geometry; only selected recipes are materialized.
# IDs are reserved, stable across projects and independent of local catalog state.
from hashlib import sha256
import struct

_RECIPES = {
    'laptop': ('Technology', ('laptop', 'computer', 'docker', 'virtual machine'), [
        ((0,0,0),(2.8,.14,1.8),(.25,.28,.32)), ((0,.86,-.85),(2.8,1.7,.12),(.18,.2,.24)),
        ((0,.86,-.77),(2.55,1.45,.035),(.08,.3,.48)),
        *[((x*.22,.09,z*.23),( .17,.035,.17),(.08,.09,.1)) for x in range(-5,6) for z in range(-2,2)],
        ((0,.09,.65),(.85,.035,.35),(.43,.45,.48))]),
    'container': ('Technology', ('docker','container','shipping'), [
        ((0,0,0),(2.8,1.25,1.25),(.05,.36,.72)),
        *[((x*.24,0,z),( .08,1.22,.08),(.09,.48,.86)) for x in range(-5,6) for z in (-.65,.65)],
        ((1.43,0,0),(.08,1.2,1.2),(.08,.25,.48)), ((1.49,0,.33),(.04,1.05,.045),(.7,.74,.78)),
        ((1.49,0,-.33),(.04,1.05,.045),(.7,.74,.78))]),
    'smartphone': ('Technology', ('phone','smartphone','mobile','app'), [
        ((0,0,0),(1.25,2.45,.15),(.16,.18,.22)), ((0,0,.085),(1.13,2.27,.025),(.07,.25,.42)),
        ((0,1.03,.105),(.27,.08,.02),(.025,.025,.03))]),
}
RECIPE_IDS = {sha256(('vrs-original-teaching-v1:'+name).encode()).hexdigest()[:32]: name for name in _RECIPES}


def recipe_inventory(project, config):
    query = _terms(config['topic'] + ' ' + config.get('niche',''))
    return [dict(id=aid, name=name.title()+' (stylized teaching model)', kind='model', format='glb',
                 description='Original simplified 3D teaching geometry; not a photorealistic product.',
                 category=_RECIPES[name][0], keywords=list(_RECIPES[name][1]), animationClips=[],
                 source='VRS original procedural recipe v1', license='Original project-generated geometry')
            for aid,name in RECIPE_IDS.items() if any(_terms(tag) in query for tag in _RECIPES[name][1])
            and aid not in catalog()]


def recipe_bytes(asset_id):
    """Deterministic, self-contained GLB with flat face normals and PBR colors."""
    name = RECIPE_IDS[asset_id]
    parts = _RECIPES[name][2]
    faces = [((1,0,0),[(1,-1,-1),(1,1,-1),(1,1,1),(1,-1,1)]),
             ((-1,0,0),[(-1,-1,1),(-1,1,1),(-1,1,-1),(-1,-1,-1)]),
             ((0,1,0),[(-1,1,-1),(-1,1,1),(1,1,1),(1,1,-1)]),
             ((0,-1,0),[(-1,-1,1),(-1,-1,-1),(1,-1,-1),(1,-1,1)]),
             ((0,0,1),[(-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)]),
             ((0,0,-1),[(1,-1,-1),(-1,-1,-1),(-1,1,-1),(1,1,-1)])]
    pos=[]; normals=[]
    for normal, corners in faces:
        for i in (0,1,2,0,2,3):
            pos.extend(v*.5 for v in corners[i]); normals.extend(normal)
    raw=struct.pack('<%sf'%len(pos),*pos)+struct.pack('<%sf'%len(normals),*normals)
    colors=list(dict.fromkeys(p[2] for p in parts))
    doc={'asset':{'version':'2.0','generator':'VRS original teaching recipe v1'},'scene':0,
         'scenes':[{'nodes':list(range(len(parts)))}],
         'nodes':[{'mesh':colors.index(c),'translation':list(t),'scale':list(s)} for t,s,c in parts],
         'meshes':[{'primitives':[{'attributes':{'POSITION':0,'NORMAL':1},'material':i}]} for i in range(len(colors))],
         'materials':[{'pbrMetallicRoughness':{'baseColorFactor':[*c,1],'metallicFactor':.25,'roughnessFactor':.45}} for c in colors],
         'buffers':[{'byteLength':len(raw)}], 'bufferViews':[{'buffer':0,'byteOffset':0,'byteLength':len(pos)*4,'target':34962},
                    {'buffer':0,'byteOffset':len(pos)*4,'byteLength':len(normals)*4,'target':34962}],
         'accessors':[{'bufferView':0,'componentType':5126,'count':36,'type':'VEC3','min':[-.5]*3,'max':[.5]*3},
                      {'bufferView':1,'componentType':5126,'count':36,'type':'VEC3'}]}
    payload=json.dumps(doc,separators=(',',':')).encode(); payload+=b' '*(-len(payload)%4)
    return struct.pack('<4sIII4s',b'glTF',2,28+len(payload)+len(raw),len(payload),b'JSON')+payload+struct.pack('<I4s',len(raw),b'BIN\0')+raw


def register_recipe(asset_id, source=None):
    """Register only exact original recipe bytes; never trust returned metadata."""
    payload=recipe_bytes(asset_id)
    if source is not None and (source.is_symlink() or not source.is_file() or source.stat().st_size != len(payload) or source.read_bytes()!=payload):
        raise ValueError('Returned recipe model does not match the approved geometry.')
    digest=sha256(payload).hexdigest()
    entries=catalog(); name=RECIPE_IDS[asset_id]
    if asset_id in entries:
        item=entries[asset_id]
        if item['sha256']!=digest or item['scope']!='global' or item['kind']!='model':
            raise ValueError('Reserved recipe ID conflicts with existing asset.')
    else:
        item=dict(id=asset_id,scope='global',owner='',name=name.title(),filename=name+'.glb',format='glb',kind='model',
                  description='Original stylized teaching model',category=_RECIPES[name][0],keywords=list(_RECIPES[name][1]),
                  source='VRS original procedural recipe v1',license='Original project-generated geometry',sha256=digest,bytes=len(payload),animationClips=[])
    target=original(item)
    if target.is_symlink() or not target.resolve().is_relative_to(LIBRARY.resolve()):
        raise ValueError('Unsafe recipe destination.')
    if target.exists():
        if hash_file(target)!=digest: raise ValueError('Recipe cache checksum mismatch.')
    else:
        target.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as temp:
            temp.write(payload); tmp=Path(temp.name)
        try:
            inspect_glb(tmp); tmp.replace(target)
        finally: tmp.unlink(missing_ok=True)
    if asset_id not in entries:
        entries[asset_id]=item; save(LIBRARY/'catalog.json',{'version':1,'assets':entries})
    return target


def returned_recipes(project, plan, *, visuals=None):
    """Validate selected recipe bytes before accepting or registering any returned asset."""
    assignments = saved(project)
    ids = {part["asset"] for scene in plan["scenes"]
           if assignments.get(scene.get("id"), {}).get("mode") not in {"image", "video"}
           for part in scene.get("storyboard", {}).get("model", {}).get("parts", [])
           if part["shape"] == "glb" and part["asset"] in RECIPE_IDS}
    root = visuals if visuals is not None else project / "visuals"
    result = []
    for aid in sorted(ids):
        source = root / "assets" / "models" / f"{aid}.glb"
        if not source.exists():
            continue  # A partial/manual scene preparation need not return every model.
        payload = recipe_bytes(aid)
        if (source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(root.resolve())
                or source.stat().st_size != len(payload) or source.read_bytes() != payload):
            raise ValueError("Returned recipe model does not match the approved geometry.")
        result.append((aid, source))
    return result


def register_returned_recipes(project, plan):
    """Import only selected, staged recipe files from verified private delivery."""
    for aid, source in returned_recipes(project, plan):
        register_recipe(aid, source)
