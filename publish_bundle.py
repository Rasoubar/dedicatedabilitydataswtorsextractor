"""Patch-day orchestrator: detects SWTOR client updates, extracts Live/PTS mirrors,
packages SwtorSim's lightweight runtime blueprint bundle, publishes a GitHub Release,
and dispatches an auto-mirror run on Rasoubar/SwtorSim.

Examples:
    python publish_bundle.py --if-changed --live-assets "C:\\Program Files (x86)\\Electronic Arts\\BioWare\\Star Wars-The Old Republic\\Assets"
    python publish_bundle.py --skip-extract --dry-run
    python publish_bundle.py --force --tag data-latest
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EXTRACTOR_ROOT = Path(__file__).resolve().parent
STATE_FILE = EXTRACTOR_ROOT / "data" / "last_published.json"
PUBLISH_OUT_DIR = EXTRACTOR_ROOT / "data" / "release_bundle"
DEFAULT_SWTORSIM_ROOT = Path.home() / "Desktop" / "SwtorSim"

COMMON_SWTOR_DIRS = (
    r"Program Files (x86)\Steam\steamapps\common\Star Wars - The Old Republic",
    r"Program Files (x86)\Electronic Arts\BioWare\Star Wars-The Old Republic",
    r"Program Files (x86)\Electronic Arts\BioWare\Star Wars - The Old Republic",
    r"Program Files\Electronic Arts\BioWare\Star Wars-The Old Republic",
    r"SteamLibrary\steamapps\common\Star Wars - The Old Republic",
    r"Games\Star Wars - The Old Republic",
)


COMMON_SWTOR_PTS_DIRS = (
    r"Program Files (x86)\Steam\steamapps\common\Star Wars - The Old Republic - PTS",
    r"Program Files (x86)\Steam\steamapps\common\Star Wars - The Old Republic - Public Test",
    r"SteamLibrary\steamapps\common\Star Wars - The Old Republic - PTS",
    r"Games\Star Wars - The Old Republic - PTS",
)


def detect_swtor_assets(env: str, saved_state: dict[str, Any]) -> Path | None:
    """Auto-detects Live or PTS SWTOR Assets/ directory from saved state or common install folders."""
    saved = str((saved_state.get(env) or {}).get("assets_path") or "").strip()
    if saved and Path(saved).is_dir():
        return Path(saved)

    if env == "pts":
        for drive in ("C", "D", "E", "F"):
            for rel in COMMON_SWTOR_PTS_DIRS:
                cand = Path(f"{drive}:\\{rel}") / "Assets"
                if cand.is_dir() and any(cand.glob("*.tor")):
                    return cand
            for rel in COMMON_SWTOR_DIRS:
                cand = Path(f"{drive}:\\{rel}") / "publictest" / "Assets"
                if cand.is_dir() and any(cand.glob("*.tor")):
                    return cand
        return None

    for drive in ("C", "D", "E", "F"):
        for rel in COMMON_SWTOR_DIRS:
            cand = Path(f"{drive}:\\{rel}") / "Assets"
            if cand.is_dir() and any(cand.glob("*.tor")):
                return cand
    return None

SWTORSIM_BUNDLE_DIRS = (
    "data/extractor/live/parsed",
    "data/extractor/live/disciplines",
    "data/extractor/pts/parsed",
    "data/extractor/pts/disciplines",
)
SWTORSIM_BUNDLE_FILES = (
    "data/extractor/live/combat_curves.json",
    "data/extractor/live/adrenals.json",
    "data/extractor/live/gear_abilities_talents.json",
    "data/extractor/live/relics.json",
    "data/extractor/pts/combat_curves.json",
    "data/extractor/pts/adrenals.json",
    "data/extractor/pts/gear_abilities_talents.json",
    "data/extractor/pts/relics.json",
)


def fingerprint_assets(assets_dir: Path) -> str:
    """Fast SHA-256 fingerprint of .tor archives and version files in a SWTOR Assets directory."""
    if not assets_dir.is_dir():
        return ""
    h = hashlib.sha256()
    candidates: list[Path] = []
    for p in sorted(assets_dir.iterdir()):
        if p.is_file() and (p.suffix.lower() == ".tor" or "version" in p.name.lower()):
            candidates.append(p)
    parent = assets_dir.parent
    if parent.is_dir():
        for p in sorted(parent.iterdir()):
            if p.is_file() and "version" in p.name.lower():
                candidates.append(p)
    for p in candidates:
        st = p.stat()
        h.update(f"{p.name}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8"))
    return h.hexdigest()


def load_state(state_path: Path = STATE_FILE) -> dict[str, Any]:
    if not state_path.is_file():
        return {}
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(state: dict[str, Any], state_path: Path = STATE_FILE) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def run_cmd(cmd: list[str], cwd: Path, dry_run: bool = False) -> None:
    print(f"[CMD] ({cwd.name}) {' '.join(cmd)}")
    if dry_run:
        return
    subprocess.run(cmd, cwd=str(cwd), check=True)


def build_swtorsim_data_bundle(swtorsim_root: Path, output_zip: Path) -> int:
    """Packages SwtorSim's lightweight parsed/disciplines/gear JSONs into a single zip."""
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    file_count = 0
    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel_dir in SWTORSIM_BUNDLE_DIRS:
            src_dir = swtorsim_root / rel_dir
            if not src_dir.is_dir():
                continue
            for p in sorted(src_dir.rglob("*")):
                if p.is_file() and "__pycache__" not in p.parts:
                    arcname = p.relative_to(swtorsim_root).as_posix()
                    zf.write(p, arcname)
                    file_count += 1
        for rel_file in SWTORSIM_BUNDLE_FILES:
            src_file = swtorsim_root / rel_file
            if src_file.is_file():
                zf.write(src_file, rel_file)
                file_count += 1
    return file_count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Detect SWTOR patches, extract Live/PTS mirrors, and publish release.")
    parser.add_argument("--live-assets", type=Path, help="Path to Live SWTOR Assets/ directory.")
    parser.add_argument("--pts-assets", type=Path, help="Path to PTS SWTOR Assets/ directory.")
    parser.add_argument("--swtorsim-root", type=Path, default=DEFAULT_SWTORSIM_ROOT, help="Path to local SwtorSim repo.")
    parser.add_argument("--if-changed", action="store_true", help="Exit early if no Assets/ fingerprint changed.")
    parser.add_argument("--force", action="store_true", help="Force extraction and publish regardless of state.")
    parser.add_argument("--skip-extract", action="store_true", help="Skip running main.py; package existing outputs.")
    parser.add_argument("--tag", default="data-latest", help="GitHub Release tag (default: data-latest).")
    parser.add_argument("--repo", default="Rasoubar/dedicatedswtorsextractor", help="Release target GitHub repo.")
    parser.add_argument("--dispatch-repo", default="Rasoubar/SwtorSim", help="GitHub repo to receive repository_dispatch.")
    parser.add_argument("--no-dispatch", action="store_true", help="Skip firing repository_dispatch.")
    parser.add_argument(
        "--local-only",
        action="store_true",
        help="Extract and copy mirrors_live.json / mirrors_pts.json straight into SwtorSim/data/ (no GitHub upload).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print actions without extracting or uploading.")
    args = parser.parse_args(argv)

    state = load_state()
    live_assets = args.live_assets or detect_swtor_assets("live", state)
    pts_assets = args.pts_assets or detect_swtor_assets("pts", state)

    if live_assets:
        print(f"[OK] Live Assets: {live_assets}")
    if pts_assets:
        print(f"[OK] PTS Assets:  {pts_assets}")
    if not live_assets and not pts_assets and not args.skip_extract:
        print("[WARN] Could not auto-detect SWTOR Assets folder.")
        if sys.stdin.isatty():
            entered = input("Paste path to your SWTOR Assets folder (or press Enter to skip): ").strip().strip('"')
            if entered and Path(entered).is_dir():
                live_assets = Path(entered)

    changed_envs: list[tuple[str, Path | None, str]] = []

    for env, assets_path in (("live", live_assets), ("pts", pts_assets)):
        if assets_path is None:
            continue
        if not assets_path.is_dir():
            print(f"[WARN] {env.upper()} assets directory not found: {assets_path}")
            continue
        fp = fingerprint_assets(assets_path)
        prev_fp = str((state.get(env) or {}).get("fingerprint") or "")
        if args.force or not args.if_changed or fp != prev_fp:
            changed_envs.append((env, assets_path, fp))
        else:
            print(f"[OK] {env.upper()} unchanged (fingerprint {fp[:12]}).")

    if args.if_changed and not args.force and not changed_envs and not args.skip_extract:
        print("[OK] No SWTOR patch detected; nothing to publish.")
        return 0

    PUBLISH_OUT_DIR.mkdir(parents=True, exist_ok=True)
    release_assets: list[Path] = []

    if not args.skip_extract:
        for env, assets_path, _fp in changed_envs:
            out_dir = EXTRACTOR_ROOT / "data" / f"extracted_{env}"
            cmd = [
                sys.executable,
                str(EXTRACTOR_ROOT / "main.py"),
                "--assets",
                str(assets_path),
                "--output",
                str(out_dir),
            ]
            if env == "pts":
                cmd.append("--pts")
            run_cmd(cmd, cwd=EXTRACTOR_ROOT, dry_run=args.dry_run)

    # Collect mirrors_live.json / mirrors_pts.json from extracted_<env> (or legacy data/extracted).
    for env in ("live", "pts"):
        candidates = [
            EXTRACTOR_ROOT / "data" / f"extracted_{env}" / "spec_abilities_strict_cascade_mirrors.json",
        ]
        if env == "live":
            candidates.append(EXTRACTOR_ROOT / "data" / "extracted" / "spec_abilities_strict_cascade_mirrors.json")
        src_mirrors = next((p for p in candidates if p.is_file()), None)
        if src_mirrors:
            dst = PUBLISH_OUT_DIR / f"mirrors_{env}.json"
            if not args.dry_run:
                shutil.copy2(src_mirrors, dst)
            release_assets.append(dst)
            print(f"[OK] Staged {dst.name} from {src_mirrors}")
            # Also sync directly into local SwtorSim/data/ so local tools & Rotation Builder get it immediately.
            if args.swtorsim_root.is_dir():
                local_dst = args.swtorsim_root / "data" / f"mirrors_{env}.json"
                if args.dry_run:
                    print(f"[DRY-RUN] Would copy {src_mirrors} -> {local_dst}")
                else:
                    shutil.copy2(src_mirrors, local_dst)
                    print(f"[OK] Synced local {local_dst}")

    if args.local_only:
        if not args.dry_run and changed_envs:
            now_iso = datetime.now(timezone.utc).isoformat()
            for env, assets_path, fp in changed_envs:
                state[env] = {
                    "fingerprint": fp,
                    "assets_path": str(assets_path),
                    "published_at": now_iso,
                    "tag": "local",
                }
            save_state(state)
            print(f"[OK] Updated {STATE_FILE}")
        print("[OK] Local mirror sync complete.")
        return 0

    bundle_zip = PUBLISH_OUT_DIR / "swtorsim_data_bundle.zip"
    if args.swtorsim_root.is_dir():
        if args.dry_run:
            print(f"[DRY-RUN] Would package {bundle_zip} from {args.swtorsim_root}")
        else:
            count = build_swtorsim_data_bundle(args.swtorsim_root, bundle_zip)
            print(f"[OK] Packaged {count} files into {bundle_zip} ({bundle_zip.stat().st_size / (1024 * 1024):.2f} MB)")
        release_assets.append(bundle_zip)
    else:
        print(f"[WARN] SwtorSim root not found at {args.swtorsim_root}; skipping data bundle zip.")

    if not release_assets:
        print("[FAIL] No release assets staged; aborting upload.")
        return 1

    # Create release if missing, then upload/clobber assets via gh CLI.
    view_cmd = ["gh", "release", "view", args.tag, "--repo", args.repo]
    release_exists = False
    if not args.dry_run:
        res = subprocess.run(view_cmd, capture_output=True)
        release_exists = res.returncode == 0

    if not release_exists:
        create_cmd = [
            "gh",
            "release",
            "create",
            args.tag,
            "--repo",
            args.repo,
            "--title",
            f"SWTOR Mirror & Blueprint Data ({args.tag})",
            "--notes",
            f"Automated data bundle published {datetime.now(timezone.utc).isoformat()}",
            *[str(a) for a in release_assets],
        ]
        run_cmd(create_cmd, cwd=EXTRACTOR_ROOT, dry_run=args.dry_run)
    else:
        upload_cmd = [
            "gh",
            "release",
            "upload",
            args.tag,
            "--repo",
            args.repo,
            "--clobber",
            *[str(a) for a in release_assets],
        ]
        run_cmd(upload_cmd, cwd=EXTRACTOR_ROOT, dry_run=args.dry_run)

    if not args.no_dispatch and args.dispatch_repo:
        dispatch_cmd = [
            "gh",
            "api",
            f"repos/{args.dispatch_repo}/dispatches",
            "-f",
            "event_type=mirrors-updated",
            "-f",
            f"client_payload[tag]={args.tag}",
        ]
        run_cmd(dispatch_cmd, cwd=EXTRACTOR_ROOT, dry_run=args.dry_run)

    if not args.dry_run and changed_envs:
        now_iso = datetime.now(timezone.utc).isoformat()
        for env, assets_path, fp in changed_envs:
            state[env] = {
                "fingerprint": fp,
                "assets_path": str(assets_path),
                "published_at": now_iso,
                "tag": args.tag,
            }
        save_state(state)
        print(f"[OK] Updated {STATE_FILE}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
