import os
import json


def detect_framework(project_path: str) -> str:
    """Detect Angular or React from the target project's file structure."""
    if not project_path:
        return "react"

    if os.path.exists(os.path.join(project_path, "angular.json")):
        return "angular"

    pkg_path = os.path.join(project_path, "package.json")
    if os.path.exists(pkg_path):
        try:
            with open(pkg_path) as f:
                pkg = json.load(f)
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
            if "@angular/core" in deps:
                return "angular"
            if "react" in deps:
                return "react"
            if "vue" in deps:
                return "vue"
        except Exception:
            pass

    return "react"
