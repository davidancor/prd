"""Add the pages of one stage scene to one project .openflow.json document.

Usage: python3 merge_pages.py <project.openflow.json> <scene.openflow.json>
"""
import json
import os
import sys
import tempfile


class MergeError(Exception):
    pass


def read_scene(path):
    try:
        with open(path, encoding="utf-8") as f:
            scene = json.load(f)
    except (OSError, ValueError) as err:
        raise MergeError(f"{path}: cannot read scene: {err}")
    pages = scene.get("pages") if isinstance(scene, dict) else None
    if not isinstance(pages, list) or not pages:
        raise MergeError(f"{path}: scene has no nonempty 'pages' list")
    for index, page in enumerate(pages):
        if not isinstance(page, dict) or not isinstance(page.get("id"), str):
            raise MergeError(f"{path}: pages[{index}] has no string 'id'")
    return scene


def read_project(path, scene):
    if not os.path.exists(path):
        return {**scene, "pages": []}
    try:
        with open(path, encoding="utf-8") as f:
            project = json.load(f)
    except (OSError, ValueError) as err:
        raise MergeError(f"{path}: cannot read project: {err}")
    if not isinstance(project, dict) or not isinstance(project.get("pages"), list):
        raise MergeError(f"{path}: project has no 'pages' list")
    return project


def merge(project, scene):
    merged = list(project["pages"])
    position = {page.get("id"): i for i, page in enumerate(merged)}
    for page in scene["pages"]:
        if page["id"] in position:
            merged[position[page["id"]]] = page
        else:
            position[page["id"]] = len(merged)
            merged.append(page)
    return {**project, "pages": merged}


def write_atomic(path, document):
    folder = os.path.dirname(os.path.abspath(path))
    handle, staged = tempfile.mkstemp(dir=folder, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as f:
        json.dump(document, f, indent=2)
        f.write("\n")
    os.replace(staged, path)


def main(argv):
    if len(argv) != 3:
        print("usage: merge_pages.py <project.openflow.json> <scene.openflow.json>", file=sys.stderr)
        return 2
    project_path, scene_path = argv[1], argv[2]
    try:
        scene = read_scene(scene_path)
        project = read_project(project_path, scene)
        write_atomic(project_path, merge(project, scene))
    except MergeError as err:
        print(err, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
