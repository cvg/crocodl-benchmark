#!/usr/bin/env python3
"""
Outputs:
  LIN_spot_sessions/overview_status.png    — all aligned (green) + failed note
  LIN_spot_sessions/overview_colors.png    — each aligned session in its own color
  LIN_spot_sessions/failed_<name>.png      — one per failed session, local odometry
"""

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pathlib import Path

CAPTURE = Path("/local/home/plukovic/mnt/capture/LIN")
MAP_ID = "2022-07-03_08.30.21"

FAILED = {
    "spot_2023-06-14-07-41_000",
    "spot_2023-06-14-09-33_002",
    "spot_2023-06-14-09-46_001",
    "spot_2023-06-14-10-03_002",
    "spot_2023-06-14-10-27_000",
    "spot_2023-06-14-10-40_003",
    "spot_2023-06-14-11-08_002",
    "spot_2023-06-20-08-50_000",
    "spot_2023-06-20-10-15_000",
    "spot_2023-06-20-10-27_002",
}


def load_traj(path, device=None):
    poses, ts = [], []
    with open(path) as f:
        for line in f:
            if line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split(",")]
            if device and device not in parts[1]:
                continue
            ts.append(int(parts[0]))
            poses.append([float(parts[6]), float(parts[7]), float(parts[8])])
    if not poses:
        return np.zeros((0, 3)), []
    return np.array(poses), ts


def duration_s(ts):
    return (ts[-1] - ts[0]) / 1e6 if len(ts) >= 2 else 0.0


def draw_navvis(ax, nav, lw=1.2, alpha=0.5):
    ax.plot(nav[:, 0], nav[:, 1], "-", color="0.5", lw=lw, alpha=alpha, zorder=1)


def set_extent(ax, trajs, pad=20):
    all_pts = np.vstack(trajs)
    ax.set_xlim(all_pts[:, 0].min() - pad, all_pts[:, 0].max() + pad)
    ax.set_ylim(all_pts[:, 1].min() - pad, all_pts[:, 1].max() + pad)


# ── load NavVis trajectory ─────────────────────────────────────────────────────
print("Loading NavVis trajectory...")
nav, _ = load_traj(CAPTURE / "sessions" / MAP_ID / "trajectories.txt", device="cam0_center")
print(f"  {len(nav)} poses")

# ── load aligned sessions ─────────────────────────────────────────────────────
reg_root = CAPTURE / "registration"
aligned = {}
for d in sorted(reg_root.iterdir()):
    if not d.name.startswith("spot_") or d.name in FAILED:
        continue
    ref = d / "trajectory_refined.txt"
    if ref.exists():
        t, ts = load_traj(ref, device="body")
        if len(t) > 5:
            aligned[d.name] = (t, ts)

print(f"  {len(aligned)} aligned, {len(FAILED)} failed")

out_dir = Path(__file__).parent / "LIN_spot_sessions"
out_dir.mkdir(exist_ok=True)

all_trajs = [t for t, _ in aligned.values()]

# ── 1. overview: all aligned in green ────────────────────────────────────────
print("Saving overview_status.png...")
fig, ax = plt.subplots(figsize=(14, 14))
ax.set_facecolor("#1a1a1a")
fig.patch.set_facecolor("#1a1a1a")
draw_navvis(ax, nav, lw=1.5, alpha=0.6)
for name, (t, ts) in aligned.items():
    ax.plot(t[:, 0], t[:, 1], "-", color="#00cc44", lw=1.5, alpha=0.7, zorder=2)
    ax.plot(t[0, 0], t[0, 1], "o", color="#00cc44", ms=4, zorder=3)
ax.plot([], [], "-", color="#00cc44", lw=2, label=f"aligned ({len(aligned)})")
ax.plot([], [], "-", color="0.5", lw=2, label="NavVis scanner path")
ax.set_title(
    f"LIN — spot sessions alignment status\n"
    f"{len(aligned)} aligned (green)  |  {len(FAILED)} failed (no map coords — see failed_*.png)",
    fontsize=12, color="white",
)
ax.legend(fontsize=10, facecolor="#333", labelcolor="white")
ax.set_xlabel("x [m]", color="white")
ax.set_ylabel("y [m]", color="white")
ax.tick_params(colors="white")
for spine in ax.spines.values():
    spine.set_edgecolor("0.4")
set_extent(ax, all_trajs + [nav], pad=15)
ax.set_aspect("equal")
fig.tight_layout()
fig.savefig(out_dir / "overview_status.png", dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
plt.close(fig)
print("  done")

# ── 2. overview: individual colors ────────────────────────────────────────────
print("Saving overview_colors.png...")
cmap = plt.cm.tab20
colors = {name: cmap(i % 20) for i, name in enumerate(aligned)}

fig, ax = plt.subplots(figsize=(14, 14))
ax.set_facecolor("#1a1a1a")
fig.patch.set_facecolor("#1a1a1a")
draw_navvis(ax, nav, lw=1.2, alpha=0.5)
for name, (t, ts) in aligned.items():
    dur = duration_s(ts)
    label = f"{name.replace('spot_2023-0', '').replace('-', ' ')}  {len(t)}kf {dur:.0f}s"
    ax.plot(t[:, 0], t[:, 1], "-", color=colors[name], lw=1.8, alpha=0.85, zorder=2, label=label)
    ax.plot(t[0, 0], t[0, 1], "o", color=colors[name], ms=5, zorder=3)
ax.set_title("LIN — aligned spot sessions (individual colors)", fontsize=12, color="white")
ax.legend(fontsize=6, facecolor="#333", labelcolor="white", ncol=2, loc="upper right")
ax.set_xlabel("x [m]", color="white")
ax.set_ylabel("y [m]", color="white")
ax.tick_params(colors="white")
for spine in ax.spines.values():
    spine.set_edgecolor("0.4")
set_extent(ax, all_trajs + [nav], pad=15)
ax.set_aspect("equal")
fig.tight_layout()
fig.savefig(out_dir / "overview_colors.png", dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
plt.close(fig)
print("  done")

# ── 3. one PNG per failed session ─────────────────────────────────────────────
print("Saving failed sessions...")
for name in sorted(FAILED):
    t, ts = load_traj(CAPTURE / "sessions" / name / "trajectories.txt", device="body")
    dur = duration_s(ts)

    fig, ax = plt.subplots(figsize=(10, 10))
    ax.set_facecolor("#1a1a1a")
    fig.patch.set_facecolor("#1a1a1a")
    if len(t) == 0:
        ax.text(0.5, 0.5, "empty", ha="center", va="center",
                transform=ax.transAxes, fontsize=14, color="white")
    else:
        xy = t[:, :2] - t[0, :2]
        ax.plot(xy[:, 0], xy[:, 1], "-", color="#ff6633", lw=2)
        ax.plot(0, 0, "go", ms=10, label="start")
        ax.plot(xy[-1, 0], xy[-1, 1], "rs", ms=10, label="end")
        ax.set_aspect("equal")
        ax.grid(True, alpha=0.2, color="0.5")
        ax.legend(fontsize=10)
        ax.set_xlabel("x [m]", color="white")
        ax.set_ylabel("y [m]", color="white")
        ax.tick_params(colors="white")
    for spine in ax.spines.values():
        spine.set_edgecolor("0.4")
    ax.set_title(
        f"FAILED  {name}\n{len(t)} kf  {dur:.1f}s  —  local odometry frame",
        fontsize=11, color="white",
    )
    fig.tight_layout()
    fig.savefig(out_dir / f"failed_{name}.png", dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"  failed_{name}.png")

print(f"\nDone → {out_dir}/")
