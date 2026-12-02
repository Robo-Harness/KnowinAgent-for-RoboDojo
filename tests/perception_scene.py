"""Analytic ray-cast renderer for perception tests: a table plane plus boxes and cylinders.

Rays go through pixel centres (u, v) = image[v, u]. Camera-frame rays are scaled to Z = 1, so the
ray parameter at a hit is the optical depth. Each object yields a ground-truth visibility mask.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from knowin_agent.perception.types import Mask
from knowin_agent.runtime.backend import CameraFrame, Observation

TABLE_Z = 0.765
WIDTH, HEIGHT = 640, 480
K = np.array([[600.0, 0.0, 319.5], [0.0, 600.0, 239.5], [0.0, 0.0, 1.0]])


def look_at(eye, target, up=(0.0, 0.0, 1.0)) -> np.ndarray:
    """Camera-to-world optical frame (+X right, +Y down, +Z forward) at eye looking at target."""
    eye, target, up = (np.asarray(v, dtype=float) for v in (eye, target, up))
    z = target - eye
    z /= np.linalg.norm(z)
    x = np.cross(z, up)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    t = np.eye(4)
    t[:3, :3] = np.c_[x, y, z]
    t[:3, 3] = eye
    return t


def top_down(x: float, y: float, height_above_table: float) -> np.ndarray:
    return look_at((x, y, TABLE_Z + height_above_table), (x, y, TABLE_Z), up=(1.0, 0.0, 0.0))


@dataclass
class Box:
    center_xy: tuple
    size: tuple  # length (along yaw), width, height
    yaw_deg: float
    z0: float = TABLE_Z

    @property
    def top_z(self) -> float:
        return self.z0 + self.size[2]

    def intersect(self, o: np.ndarray, d: np.ndarray) -> np.ndarray:
        a = math.radians(self.yaw_deg)
        r = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
        centre = np.array([self.center_xy[0], self.center_xy[1], self.z0 + self.size[2] / 2])
        lo_ = (o - centre) @ r
        ld = d @ r
        half = np.asarray(self.size) / 2
        with np.errstate(divide="ignore", invalid="ignore"):
            t1 = (-half - lo_) / ld
            t2 = (half - lo_) / ld
        t1 = np.where(np.abs(ld) < 1e-12, np.where(np.abs(lo_) <= half, -np.inf, np.inf), t1)
        t2 = np.where(np.abs(ld) < 1e-12, np.where(np.abs(lo_) <= half, np.inf, -np.inf), t2)
        tmin = np.minimum(t1, t2).max(axis=1)
        tmax = np.maximum(t1, t2).min(axis=1)
        return np.where((tmax >= tmin) & (tmin > 0), tmin, np.inf)


@dataclass
class Cylinder:
    """Solid or hollow (r_inner > 0) finite cylinder from `base` along `axis` with flat caps."""

    base: tuple
    axis: tuple
    length: float
    r_outer: float
    r_inner: float = 0.0

    def intersect(self, o: np.ndarray, d: np.ndarray) -> np.ndarray:
        a = np.asarray(self.axis, dtype=float)
        a /= np.linalg.norm(a)
        w = o - np.asarray(self.base, dtype=float)
        da, wa = d @ a, w @ a
        dp = d - da[:, None] * a
        wp = w - wa * a
        best = np.full(len(d), np.inf)

        def keep(t, ok):
            nonlocal best
            ok = ok & (t > 1e-9)
            best = np.where(ok & (t < best), t, best)

        for radius in (self.r_outer, self.r_inner):
            if radius <= 0:
                continue
            qa = (dp * dp).sum(axis=1)
            qb = 2 * (dp @ wp)
            qc = wp @ wp - radius ** 2
            disc = qb * qb - 4 * qa * qc
            ok = (disc >= 0) & (qa > 1e-15)
            root = np.sqrt(np.where(ok, disc, 0))
            for sign in (-1, 1):
                with np.errstate(divide="ignore", invalid="ignore"):
                    t = (-qb + sign * root) / (2 * qa)
                s = wa + t * da
                keep(t, ok & (s >= 0) & (s <= self.length))
        for s_cap in (0.0, self.length):
            with np.errstate(divide="ignore", invalid="ignore"):
                t = (s_cap - wa) / da
            p = w + t[:, None] * d
            rho = np.linalg.norm(p - (p @ a)[:, None] * a, axis=1)
            keep(t, (np.abs(da) > 1e-12) & (rho <= self.r_outer) & (rho >= self.r_inner))
        return best


@dataclass
class Scene:
    objects: dict = field(default_factory=dict)  # name -> (shape, rgb colour)
    table_z: float = TABLE_Z
    table_rgb: tuple = (150, 150, 145)

    def add(self, name: str, shape, rgb) -> "Scene":
        self.objects[name] = (shape, tuple(rgb))
        return self

    def render(self, name: str, extrinsics: np.ndarray, *, depth_bias: float = 0.0,
               intrinsics: np.ndarray = K, size=(WIDTH, HEIGHT)) -> tuple[CameraFrame, dict]:
        w, h = size
        vv, uu = np.mgrid[0:h, 0:w]
        rays = np.linalg.solve(intrinsics, np.stack([uu.ravel(), vv.ravel(), np.ones(uu.size)]).astype(float)).T
        d = rays @ extrinsics[:3, :3].T
        o = extrinsics[:3, 3]
        with np.errstate(divide="ignore", invalid="ignore"):
            t_table = (self.table_z - o[2]) / d[:, 2]
        hits = [np.where(t_table > 0, t_table, np.inf)]
        names = list(self.objects)
        hits += [self.objects[n][0].intersect(o, d) for n in names]
        stack = np.stack(hits)
        label = np.argmin(stack, axis=0)
        depth = stack[label, np.arange(stack.shape[1])]
        rgb = np.zeros((h * w, 3), dtype=np.uint8)
        rgb[:] = self.table_rgb
        masks = {}
        for i, n in enumerate(names, start=1):
            sel = label == i
            rgb[sel] = self.objects[n][1]
            masks[n] = sel.reshape(h, w)
        depth = np.where(np.isfinite(depth), depth + depth_bias, np.nan).reshape(h, w)
        frame = CameraFrame(name=name, rgb=rgb.reshape(h, w, 3), intrinsics=intrinsics.copy(),
                            extrinsics=extrinsics.copy(), depth=depth)
        return frame, masks


def observation(*frames: CameraFrame, tick: int = 0) -> Observation:
    return Observation(tick=tick, arms={}, cameras={f.name: f for f in frames})


class FakeSegmenter:
    """Returns ground-truth masks for known phrases; records every phrase asked for."""

    def __init__(self, masks_by_camera: dict, vocabulary: dict, scores: Optional[dict] = None):
        self.masks_by_camera = masks_by_camera  # id(rgb) -> {object: mask}
        self.vocabulary = vocabulary  # phrase -> [object names]
        self.scores = scores or {}
        self.calls: list[str] = []

    def segment(self, rgb, text, *, max_masks=8, min_score=0.5):
        self.calls.append(text)
        masks = self.masks_by_camera[id(rgb)]
        out = [Mask(self.scores.get(n, 0.95), masks[n].copy()) for n in self.vocabulary.get(text, [])
               if n in masks and masks[n].sum() > 0]
        return [m for m in out if m.score >= min_score][:max_masks]
