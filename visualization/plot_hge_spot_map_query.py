#!/usr/bin/env python3
"""
Plot HGE spot sessions colored by map/query/unassigned status, with NavVis trajectory.

Run on lamar:
    python3 visualization/plot_hge_spot_map_query.py

Saves PNGs to /media/HD18TB/armadillo/capture/HGE/viz/spot_map_query/
"""

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pathlib import Path

CAPTURE = Path("/media/HD18TB/armadillo/capture/HGE")
NAVVIS_ID = "2022-02-06_12.55.11+2022-02-26_16.21.10"

MAP_SESSIONS = {
    'spot_2023-06-06-06-26_000',
    'spot_2023-06-06-06-44_003',
    'spot_2023-06-06-06-57_000', 'spot_2023-06-06-06-57_001', 'spot_2023-06-06-06-57_002', 'spot_2023-06-06-06-57_003',
    'spot_2023-06-06-07-04_000', 'spot_2023-06-06-07-04_001', 'spot_2023-06-06-07-04_002',
    'spot_2023-06-06-07-25_000', 'spot_2023-06-06-07-25_001', 'spot_2023-06-06-07-25_002', 'spot_2023-06-06-07-25_003',
    'spot_2023-06-06-07-54_000',
    'spot_2023-06-06-08-01_000', 'spot_2023-06-06-08-01_001', 'spot_2023-06-06-08-01_002',
    'spot_2023-06-06-08-11_001', 'spot_2023-06-06-08-11_003', 'spot_2023-06-06-08-11_004',
    'spot_2023-07-26-10-37_002', 'spot_2023-07-26-10-37_003',
    'spot_2023-07-26-10-47_002',
    'spot_2023-07-26-10-54_000', 'spot_2023-07-26-10-54_001', 'spot_2023-07-26-10-54_002', 'spot_2023-07-26-10-54_003',
    'spot_2023-07-26-10-54_007', 'spot_2023-07-26-10-54_008',
    'spot_2023-07-26-11-10_000', 'spot_2023-07-26-11-10_001', 'spot_2023-07-26-11-10_002', 'spot_2023-07-26-11-10_003',
}
QUERY_SESSIONS = {
    'spot_2023-06-06-06-26_001', 'spot_2023-06-06-06-26_002', 'spot_2023-06-06-06-26_003',
    'spot_2023-06-06-06-44_000', 'spot_2023-06-06-06-44_001', 'spot_2023-06-06-06-44_002',
    'spot_2023-06-06-07-17_000',
    'spot_2023-06-06-07-19_000', 'spot_2023-06-06-07-19_001', 'spot_2023-06-06-07-19_002',
    'spot_2023-06-06-07-33_000', 'spot_2023-06-06-07-33_001', 'spot_2023-06-06-07-33_002',
    'spot_2023-06-06-07-49_000',
    'spot_2023-06-06-07-54_001',
    'spot_2023-06-06-08-11_000', 'spot_2023-06-06-08-11_002',
    'spot_2023-07-26-10-47_000', 'spot_2023-07-26-10-47_001', 'spot_2023-07-26-10-47_003',
}

COLORS = {
    'map':        '#4292C6',  # blue
    'query':      '#D73027',  # red
    'unassigned': '#F4A582',  # orange
    'navvis':     '0.6',
}


def parent(session_id):
    """Strip trailing _NNN subsession index."""
    parts = session_id.rsplit('_', 1)
    if len(parts) == 2 and parts[1].isdigit():
        return parts[0]
    return session_id


def role(session_id):
    if session_id in MAP_SESSIONS:
        return 'map'
    if session_id in QUERY_SESSIONS:
        return 'query'
    return 'unassigned'


def load_traj(path, device_filter=None):
    poses = []
    with open(path) as f:
        for line in f:
            if line.startswith('#'):
                continue
            parts = [p.strip() for p in line.split(',')]
            if device_filter and device_filter not in parts[1]:
                continue
            poses.append([float(parts[6]), float(parts[7]), float(parts[8])])
    return np.array(poses) if poses else np.zeros((0, 3))


def set_extent(ax, trajs, pad=15):
    pts = np.vstack([t for t in trajs if len(t) > 0])
    ax.set_xlim(pts[:, 0].min() - pad, pts[:, 0].max() + pad)
    ax.set_ylim(pts[:, 1].min() - pad, pts[:, 1].max() + pad)


# ── Load NavVis ────────────────────────────────────────────────────────────────
print("Loading NavVis trajectory...")
nav = load_traj(CAPTURE / "sessions" / NAVVIS_ID / "trajectories.txt", device_filter="cam0_center")
print(f"  {len(nav)} poses")

# ── Load aligned spot sessions ─────────────────────────────────────────────────
sessions = {}
for d in sorted((CAPTURE / "sessions").iterdir()):
    if not d.name.startswith("spot_"):
        continue
    at = d / "proc" / "alignment_trajectories.txt"
    if not at.exists():
        continue
    t = load_traj(at, device_filter="body")
    if len(t) > 2:
        sessions[d.name] = t

print(f"  {len(sessions)} aligned spot sessions")

by_role = {'map': {}, 'query': {}, 'unassigned': {}}
for name, t in sessions.items():
    by_role[role(name)][name] = t

for r, d in by_role.items():
    print(f"  {r}: {len(d)}")

out_dir = CAPTURE / "viz" / "spot_map_query"
out_dir.mkdir(parents=True, exist_ok=True)

all_trajs = list(sessions.values()) + [nav]

# ── Plot 1: map / query / unassigned overview ──────────────────────────────────
print("Saving overview.png...")
fig, ax = plt.subplots(figsize=(14, 14))
ax.set_facecolor("#1a1a1a")
fig.patch.set_facecolor("#1a1a1a")

if len(nav) > 0:
    ax.plot(nav[:, 0], nav[:, 1], "-", color=COLORS['navvis'], lw=1.2, alpha=0.5, zorder=1, label="NavVis")

for r in ('map', 'query', 'unassigned'):
    first = True
    for name, t in sorted(by_role[r].items()):
        lbl = f"{r} ({len(by_role[r])})" if first else None
        first = False
        ax.plot(t[:, 0], t[:, 1], "-", color=COLORS[r], lw=1.8, alpha=0.8, zorder=2, label=lbl)
        ax.plot(t[0, 0], t[0, 1], "o", color=COLORS[r], ms=4, zorder=3)

ax.legend(fontsize=11, facecolor="#333", labelcolor="white", loc="upper right")
ax.set_title("HGE — Spot sessions: map / query / unassigned", fontsize=13, color="white")
ax.set_xlabel("x [m]", color="white")
ax.set_ylabel("y [m]", color="white")
ax.tick_params(colors="white")
for spine in ax.spines.values():
    spine.set_edgecolor("0.4")
set_extent(ax, all_trajs)
ax.set_aspect("equal")
fig.tight_layout()
fig.savefig(out_dir / "overview.png", dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
plt.close(fig)
print("  done")

# ── Plot 2: individual colors per parent session ───────────────────────────────
print("Saving individual_colors.png...")
parent_sessions = sorted({parent(n) for n in sessions})
cmap = plt.cm.tab20
colors_ind = {p: cmap(i % 20) for i, p in enumerate(parent_sessions)}

fig, ax = plt.subplots(figsize=(14, 14))
ax.set_facecolor("#1a1a1a")
fig.patch.set_facecolor("#1a1a1a")
if len(nav) > 0:
    ax.plot(nav[:, 0], nav[:, 1], "-", color=COLORS['navvis'], lw=1.2, alpha=0.5, zorder=1)

plotted = set()
for name, t in sorted(sessions.items()):
    p = parent(name)
    r = role(name)
    lbl = f"{p} [{r}]" if p not in plotted else None
    plotted.add(p)
    ax.plot(t[:, 0], t[:, 1], "-", color=colors_ind[p], lw=1.8, alpha=0.85, zorder=2, label=lbl)
    ax.plot(t[0, 0], t[0, 1], "o", color=colors_ind[p], ms=4, zorder=3)

ax.legend(fontsize=7, facecolor="#333", labelcolor="white", ncol=2, loc="upper right")
ax.set_title("HGE — Spot sessions (individual colors, role in brackets)", fontsize=13, color="white")
ax.set_xlabel("x [m]", color="white")
ax.set_ylabel("y [m]", color="white")
ax.tick_params(colors="white")
for spine in ax.spines.values():
    spine.set_edgecolor("0.4")
set_extent(ax, all_trajs)
ax.set_aspect("equal")
fig.tight_layout()
fig.savefig(out_dir / "individual_colors.png", dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
plt.close(fig)
print("  done")

print(f"\nDone → {out_dir}/")
