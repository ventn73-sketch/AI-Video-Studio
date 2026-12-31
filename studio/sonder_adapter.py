"""Build an in-memory Comfy API graph ending in SonderSaveVideo."""
from __future__ import annotations

import copy
import re
from pathlib import Path

SAVED_PROJECT_NODE = "9900"
SAVED_VIDEO_NODE = "9901"


def project_id(name: str) -> str:
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in name)
    return safe.strip().replace(" ", "-") or "untitled"


def build_graph(base: dict, prompt: str, negative: str, stamp: str, scene: int,
                duration_seconds: int, project_name: str, *, create_project: bool) -> dict:
    """Use the existing LTX nodes, replacing only its terminal SaveVideo node."""
    graph = copy.deepcopy(base)
    required = {"5508", "5509", "5014:5506", "5511", "5512", "5518:5538", "4852"}
    missing = sorted(required - graph.keys())
    if missing:
        raise KeyError(f"LTX25_FAST_API.json missing required nodes: {missing}")
    if SAVED_PROJECT_NODE in graph or SAVED_VIDEO_NODE in graph:
        raise ValueError("Sonder adapter node id conflicts with source workflow")

    graph["5508"]["inputs"]["value"] = prompt
    graph["5509"]["inputs"]["value"] = negative
    graph["5014:5506"]["inputs"]["value"] = False
    graph["5511"]["inputs"]["value"] = 16
    graph["5512"]["inputs"]["value"] = int(duration_seconds)
    graph.pop("4852")

    graph[SAVED_PROJECT_NODE] = {
        "class_type": "SonderEditor",
        "inputs": {
            "project": "+ Create New" if create_project else project_id(project_name),
            "project_name": project_name,
            "fps": 16.0,
            "width": 576,
            "height": 1024,
        },
    }
    graph[SAVED_VIDEO_NODE] = {
        "class_type": "SonderSaveVideo",
        "inputs": {
            "project": [SAVED_PROJECT_NODE, 0],
            "frames": ["5518:5538", 0],
            "filename_prefix": f"Studio_{stamp}_scene_{scene:02d}",
            "fps": 16.0,
            "mode": "Video",
            "place_audio_on_timeline": False,
            "mark_queue_complete": False,
            "custom_output_kind": "Video File",
            "custom_container": "mp4",
            "custom_video_codec": "libx264",
            "custom_pix_fmt": "yuv420p",
            "custom_audio_codec": "aac",
            "color_drift_correction": False,
        },
    }
    return graph


def outputs_to_path(outputs: dict, output_root: Path) -> Path | None:
    """Read Sonder's recorded UI output or returned absolute path from history."""
    for node in outputs.values():
        if not isinstance(node, dict):
            continue
        for item in node.get("sonder_video", []):
            if isinstance(item, dict) and item.get("filename"):
                return output_root / item.get("subfolder", "") / item["filename"]
        for item in node.get("videos", []):
            if isinstance(item, dict) and item.get("filename"):
                return output_root / item.get("subfolder", "") / item["filename"]
        for value in node.get("result", []):
            if isinstance(value, str) and value.lower().endswith(".mp4"):
                return Path(value)
    return None
